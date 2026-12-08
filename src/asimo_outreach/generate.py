"""Проверка писем, которые пишет агент, и очередь компаний без письма."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from asimo_outreach.db import Database
from asimo_outreach.email_extract import email_rank
from asimo_outreach.industries import INDUSTRIES
from asimo_outreach.solutions import SOLUTIONS

MIN_WORDS = 90
MAX_WORDS = 140
MAX_SUBJECT = 60
MAX_SITE_TEXT = 6000

PHONE = "+375336968993"
SIGNATURE = (
    "С уважением,\nКоманда ASIMO\nhttps://asimo.by\ninfo@asimo.by\n" + PHONE
)
UNSUBSCRIBE_LINE = (
    "Если вы не хотите получать письма от ASIMO, "
    "ответьте на это письмо словом «отписка». Мы больше не напишем на этот адрес."
)

PRICE_RE = re.compile(
    r"(?i)(\d+\s*(?:руб(?:л\w*)?|byn|rub|usd|eur)\b|[$€₽]|\bпрайс\b|\bтариф\w*\b|"
    r"\bскидк\w*\b|\d+\s*%)"
)
_BLOCKING_DRAFT = {"draft", "in_review", "approved", "sent", "bounced", "rejected"}


class LetterError(ValueError):
    pass


@dataclass
class SaveStats:
    saved: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def offers_for(industry: str) -> list[str]:
    return [
        str(meta["title"])
        for meta in SOLUTIONS.values()
        if industry in meta["fits"]  # type: ignore[operator]
    ]


def ensure_signature(body: str) -> str:
    text = (body or "").strip()
    lowered = text.lower()
    if not ("asimo.by" in lowered and "info@asimo.by" in lowered and "с уважением" in lowered):
        text = f"{text}\n\n{SIGNATURE}".strip()
    if PHONE not in text:
        text = f"{text.rstrip()}\n{PHONE}"
    return text


def extra_numbers(body: str, allowed_text: str) -> set[str]:
    allowed = set(re.findall(r"\d+", allowed_text or ""))
    allowed.add(PHONE.lstrip("+"))
    return set(re.findall(r"\d+", body)) - allowed


def validate_letter(subject: str, body: str, *, allowed_text: str = "") -> None:
    if not subject or "\n" in subject or "\r" in subject:
        raise LetterError("пустая или многострочная тема")
    if len(subject) > MAX_SUBJECT:
        raise LetterError(f"тема длиннее {MAX_SUBJECT} символов")
    words = count_words(body)
    if words < MIN_WORDS or words > MAX_WORDS:
        raise LetterError(f"в письме {words} слов, нужно {MIN_WORDS}–{MAX_WORDS}")
    lowered = body.lower()
    if "asimo.by" not in lowered or "info@asimo.by" not in lowered:
        raise LetterError("в письме нет подписи asimo.by и info@asimo.by")
    if "с уважением" not in lowered:
        raise LetterError("в письме нет подписи")
    if PRICE_RE.search(body):
        raise LetterError("в письме есть конкретная цена, скидка или процент")
    if "консультац" not in lowered or "бесплатн" not in lowered:
        raise LetterError("в письме нет бесплатной консультации")
    if "экономическ" not in lowered:
        raise LetterError("в письме нет консультации по экономической эффективности")
    if not re.search(r"стоит|стоимост", lowered) or "прибыл" not in lowered:
        raise LetterError("в письме нет расчёта стоимости автоматизации и прибыли от внедрения")
    if PHONE not in body:
        raise LetterError("в письме нет телефона ASIMO")
    if extra_numbers(body, allowed_text):
        raise LetterError("в письме есть цифры, которых нет в данных компании и тексте сайта")
    if not re.search(r"[А-Яа-яЁё]", body):
        raise LetterError("письмо должно быть на русском")


def choose_email(emails: list[str], *, suppressed: set[str], already_sent: set[str]) -> str | None:
    blocked = {item.lower() for item in suppressed} | {item.lower() for item in already_sent}
    candidates = [email for email in emails if email.lower() not in blocked]
    if not candidates:
        return None
    return sorted(candidates, key=email_rank)[0]


def with_unsubscribe(body: str) -> str:
    if UNSUBSCRIBE_LINE in body:
        return body
    return f"{body.rstrip()}\n\n{UNSUBSCRIBE_LINE}"


def pending_companies(db: Database, *, limit: int = 30) -> list[dict]:
    suppressed = db.suppressed_emails()
    already_sent = db.sent_emails()
    queue: list[dict] = []
    seen: set[str] = set()
    for company in db.companies_for_analysis():
        emails = db.emails_for_company(int(company["id"]))
        email = choose_email(emails, suppressed=suppressed, already_sent=already_sent)
        if not email or email.lower() in seen:
            continue
        drafts = db.drafts_for_email(email)
        if any(row["status"] in _BLOCKING_DRAFT for row in drafts):
            continue
        site_text = db.page_text(int(company["id"]))[:MAX_SITE_TEXT]
        queue.append(
            {
                "company_id": int(company["id"]),
                "name": company["name"],
                "city": company["city"] or "",
                "country": company["country"],
                "industry": company["industry"],
                "industry_label": INDUSTRIES.get(company["industry"], company["industry"]),
                "website": company["website"] or "",
                "email": email,
                "description": company["description"] or "",
                "site_text": site_text,
                "asimo_offers": offers_for(company["industry"]),
            }
        )
        seen.add(email.lower())
        if len(queue) >= limit:
            break
    return queue


def _allowed_text(company: dict, site_text: str) -> str:
    return "\n".join(
        [
            str(company["name"]),
            str(company["city"] or ""),
            str(company["description"] or ""),
            site_text,
        ]
    )


def save_letter(
    db: Database,
    *,
    company_id: int,
    subject: str,
    body: str,
    force: bool = False,
) -> int:
    company = db.conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if company is None or company["excluded_reason"]:
        raise LetterError(f"компания {company_id} не найдена или исключена")
    suppressed = db.suppressed_emails()
    already_sent = db.sent_emails()
    email = choose_email(
        db.emails_for_company(company_id),
        suppressed=suppressed,
        already_sent=already_sent,
    )
    if not email:
        raise LetterError(f"у компании {company_id} нет свободного общего email")
    existing = db.drafts_for_email(email)
    if any(row["status"] == "sent" for row in existing):
        raise LetterError(f"на {email} уже отправляли")
    if existing and not force:
        raise LetterError(f"для {email} письмо уже есть")
    clean_subject = re.sub(r"[\r\n]+", " ", subject or "").strip()
    clean_body = ensure_signature(body)
    allowed = _allowed_text(dict(company), db.page_text(company_id))
    validate_letter(clean_subject, clean_body, allowed_text=allowed)
    return db.add_draft(
        {
            "company_id": company_id,
            "email": email,
            "subject": clean_subject,
            "body": clean_body,
            "word_count": count_words(clean_body),
            "solution_ids": "[]",
            "status": "draft",
        }
    )


def save_letters(db: Database, items: list[dict], *, force: bool = False) -> SaveStats:
    stats = SaveStats()
    for index, item in enumerate(items, start=1):
        try:
            company_id = int(item["company_id"])
        except (KeyError, TypeError, ValueError):
            stats.errors.append(f"запись {index}: нет company_id")
            continue
        try:
            save_letter(
                db,
                company_id=company_id,
                subject=str(item.get("subject") or ""),
                body=str(item.get("body") or ""),
                force=force,
            )
        except LetterError as exc:
            stats.errors.append(f"компания {company_id}: {exc}")
            continue
        stats.saved += 1
    return stats


def load_letter_items(raw: str) -> list[dict]:
    payload = json.loads(raw)
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    raise LetterError("JSON писем должен быть объектом или списком")
