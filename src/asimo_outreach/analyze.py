"""Краткое описание сайта и выбор 1–2 решений ASIMO через LLM."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import httpx

from asimo_outreach.config import Settings
from asimo_outreach.db import Database
from asimo_outreach.solutions import SOLUTIONS, allowed_solutions, default_solutions, fits

_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LLMError(RuntimeError):
    pass


@dataclass
class AnalyzeStats:
    analyzed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def parse_json_object(text: str) -> dict:
    raw = text.strip()
    raw = _JSON_FENCE.sub("", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("в ответе модели нет JSON")
    payload = json.loads(raw[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("JSON модели не объект")
    return payload


def coerce_solutions(industry: str, raw_ids: object) -> list[str]:
    picked: list[str] = []
    if isinstance(raw_ids, list):
        for item in raw_ids:
            sid = str(item).strip()
            if fits(industry, sid) and sid not in picked:
                picked.append(sid)
            if len(picked) == 2:
                break
    if not picked:
        return default_solutions(industry)[:2]
    return picked


def company_corpus(description: str, page_text: str) -> str:
    parts = [part.strip() for part in (description, page_text) if part and part.strip()]
    return "\n".join(parts)[:12_000]


def chat_json(settings: Settings, system: str, user: str, *, client: httpx.Client | None = None) -> dict:
    if not settings.llm_api_key:
        raise LLMError("не задан ASIMO_LLM_API_KEY")
    owns = client is None
    http = client or httpx.Client(timeout=60)
    payload = {
        "model": settings.llm_model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
    try:
        response = http.post(
            f"{settings.llm_base_url}/chat/completions",
            headers=headers,
            json={**payload, "response_format": {"type": "json_object"}},
        )
        if response.status_code == 400:
            response = http.post(
                f"{settings.llm_base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
        if response.status_code in {401, 403}:
            raise LLMError("ключ модели отклонён")
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        return parse_json_object(content)
    except LLMError:
        raise
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise LLMError(f"не удалось прочитать ответ модели: {exc.__class__.__name__}") from exc
    finally:
        if owns:
            http.close()


def _prompt(industry_label: str, options: list[str], corpus: str) -> tuple[str, str]:
    catalog = "\n".join(
        f"- {sid}: {SOLUTIONS[sid]['title']}" for sid in options
    )
    system = (
        "Ты аналитик ASIMO. Отвечай только JSON-объектом "
        '{"summary":"...","solution_ids":["..."]}. '
        "summary — 2–4 предложения на русском и только факты из переданного текста. "
        "Если фактов нет, summary пустая строка. Никаких цен, процентов и догадок. "
        "solution_ids — 1 или 2 идентификатора из списка, которые подходят этому бизнесу."
    )
    user = (
        f"Отрасль: {industry_label}\n"
        f"Допустимые решения:\n{catalog}\n\n"
        f"Текст сайта и описание:\n{corpus}"
    )
    return system, user


def analyze_companies(
    db: Database,
    settings: Settings,
    *,
    client: httpx.Client | None = None,
) -> AnalyzeStats:
    from asimo_outreach.industries import INDUSTRIES

    stats = AnalyzeStats()
    for company in db.companies_for_analysis():
        corpus = company_corpus(company["description"], db.page_text(int(company["id"])))
        if len(corpus) < 40:
            stats.skipped += 1
            continue
        industry = company["industry"]
        options = allowed_solutions(industry)
        system, user = _prompt(INDUSTRIES.get(industry, industry), options, corpus)
        try:
            payload = chat_json(settings, system, user, client=client)
        except LLMError as exc:
            stats.errors.append(f"{company['name']}: {exc}")
            continue
        summary = str(payload.get("summary") or "").strip()
        if not summary:
            summary = "Открытый текст сайта не дал проверяемых фактов о компании."
        summary = re.sub(r"\s+", " ", summary)[:1200]
        solutions = coerce_solutions(industry, payload.get("solution_ids"))
        db.save_analysis(int(company["id"]), summary, json.dumps(solutions, ensure_ascii=False), settings.llm_model)
        stats.analyzed += 1
    return stats
