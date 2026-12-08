"""Письмо на русском: одна идея, один кейс, без цены и без выдуманных фактов."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from asimo_outreach.db import Database
from asimo_outreach.email_extract import email_rank
from asimo_outreach.industries import INDUSTRIES
from asimo_outreach.solutions import SOLUTIONS, default_solutions, fits

MIN_WORDS = 90
MAX_WORDS = 140
MAX_SUBJECT = 60

SIGNATURE = "С уважением,\nКоманда ASIMO\nhttps://asimo.by\ninfo@asimo.by"
UNSUBSCRIBE_LINE = (
    "Если вы не хотите получать письма от ASIMO, "
    "ответьте на это письмо словом «отписка». Мы больше не напишем на этот адрес."
)

INTRO = (
    "Здравствуйте!\n\n"
    "Пишем из ASIMO (asimo.by). Помогаем компаниям в Беларуси и России "
    "автоматизировать ответы клиентам, запись и учёт заявок, чтобы обращения "
    "не терялись в чатах, на почте и на сайте."
)
CTA = (
    "Если тема вам близка, ответьте на это письмо. "
    "Предложим, как подключить сценарий рядом с текущим способом работы, "
    "без замены всего сразу."
)

PRICE_RE = re.compile(
    r"(?i)(\d+\s*(?:руб(?:л\w*)?|byn|rub|usd|eur)\b|[$€₽]|\bпрайс\b|\bтариф\w*\b|"
    r"\bстоимост\w*\b|\bскидк\w*\b|\bцен[аыеуой]\b|\d+\s*%)"
)
_YOUR_RE = re.compile(r"(?i)(?<![а-яё])ваш")
_DIGIT_RE = re.compile(r"\d")


class LetterError(ValueError):
    pass


@dataclass
class Letter:
    subject: str
    body: str
    word_count: int
    solution_ids: list[str]


@dataclass
class GenerateStats:
    drafts: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def one_line(value: str, *, max_words: int = 8) -> str:
    words = re.sub(r"\s+", " ", value or "").strip().split()
    return " ".join(words[:max_words])


def load_case_overrides(path: Path | None = None) -> dict[str, str]:
    file = path or Path("data/cases.json")
    if not file.exists():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LetterError("data/cases.json должен быть объектом")
    overrides: dict[str, str] = {}
    for key, value in data.items():
        if key.startswith("_") or key not in SOLUTIONS:
            continue
        text = str(value).strip()
        if text:
            overrides[key] = text
    return overrides


def idea_is_safe(idea: str) -> bool:
    """Абзац идеи от модели: без цены, цифр и утверждений «у вас»."""
    text = re.sub(r"\s+", " ", (idea or "")).strip()
    words = count_words(text)
    if words < 18 or words > 32:
        return False
    if "\n" in idea:
        return False
    if PRICE_RE.search(text) or _YOUR_RE.search(text) or _DIGIT_RE.search(text):
        return False
    if not re.search(r"[А-Яа-яЁё]", text):
        return False
    return True


def validate_letter(subject: str, body: str) -> None:
    if not subject or "\n" in subject or "\r" in subject:
        raise LetterError("пустая или многострочная тема")
    if len(subject) > MAX_SUBJECT:
        raise LetterError(f"тема длиннее {MAX_SUBJECT} символов")
    words = count_words(body)
    if words < MIN_WORDS or words > MAX_WORDS:
        raise LetterError(f"в письме {words} слов, нужно {MIN_WORDS}–{MAX_WORDS}")
    lowered = body.lower()
    if "asimo.by" not in lowered or "info@asimo.by" not in lowered:
        raise LetterError("в письме нет подписи asimo.by")
    if "с уважением" not in lowered:
        raise LetterError("в письме нет подписи")
    if PRICE_RE.search(body):
        raise LetterError("в письме есть цена или скидка")
    if not re.search(r"[А-Яа-яЁё]", body):
        raise LetterError("письмо должно быть на русском")


def solutions_for_company(industry: str, stored: list[str]) -> list[str]:
    picked = [sid for sid in stored if fits(industry, sid)]
    if not picked:
        picked = default_solutions(industry)
    return picked[:2]


def build_letter(
    *,
    name: str,
    city: str,
    industry: str,
    solution_ids: list[str],
    idea_override: str | None = None,
    case_overrides: dict[str, str] | None = None,
) -> Letter:
    if industry not in INDUSTRIES:
        raise LetterError(f"неизвестная отрасль: {industry}")
    chosen = solutions_for_company(industry, solution_ids)
    primary = chosen[0]
    meta = SOLUTIONS[primary]
    idea = str(meta["idea"])
    if idea_override and idea_is_safe(idea_override):
        idea = re.sub(r"\s+", " ", idea_override).strip()
    case = (case_overrides or {}).get(primary) or str(meta["case"])
    company = one_line(name) or "вашей компании"
    place = one_line(city, max_words=4) or "вашем городе"
    address = f"Письмо для «{company}», {place}. Отрасль: {INDUSTRIES[industry]}."
    body = "\n\n".join(
        [
            INTRO,
            address,
            f"Идея: {idea}",
            f"Кейс: {case}",
            CTA,
            SIGNATURE,
        ]
    )
    subject = str(meta["subject"])
    validate_letter(subject, body)
    return Letter(subject, body, count_words(body), chosen)


def with_unsubscribe(body: str) -> str:
    if UNSUBSCRIBE_LINE in body:
        return body
    return f"{body.rstrip()}\n\n{UNSUBSCRIBE_LINE}"


def choose_email(emails: list[str], *, suppressed: set[str], already_sent: set[str]) -> str | None:
    candidates = [
        email
        for email in emails
        if email not in suppressed and email not in already_sent
    ]
    if not candidates:
        return None
    return sorted(candidates, key=email_rank)[0]


def generate_letters(
    db: Database,
    *,
    force: bool = False,
    case_file: Path | None = None,
) -> GenerateStats:
    stats = GenerateStats()
    overrides = load_case_overrides(case_file)
    suppressed = db.suppressed_emails()
    already_sent = db.sent_emails()
    for company in db.companies_for_letters():
        emails = db.emails_for_company(int(company["id"]))
        email = choose_email(emails, suppressed=suppressed, already_sent=already_sent)
        if not email:
            stats.skipped += 1
            continue
        existing = db.drafts_for_email(email)
        if existing and not force:
            stats.skipped += 1
            continue
        if any(row["status"] == "sent" for row in existing):
            stats.skipped += 1
            continue
        try:
            stored = json.loads(company["solution_ids"])
        except (TypeError, json.JSONDecodeError):
            stored = []
        try:
            letter = build_letter(
                name=company["name"],
                city=company["city"] or "",
                industry=company["industry"],
                solution_ids=stored if isinstance(stored, list) else [],
                case_overrides=overrides,
            )
        except LetterError as exc:
            stats.errors.append(f"{company['name']}: {exc}")
            continue
        db.add_draft(
            {
                "company_id": int(company["id"]),
                "email": email,
                "subject": letter.subject,
                "body": letter.body,
                "word_count": letter.word_count,
                "solution_ids": json.dumps(letter.solution_ids, ensure_ascii=False),
            }
        )
        stats.drafts += 1
    return stats
