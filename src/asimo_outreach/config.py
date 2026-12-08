"""Настройки из окружения и .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    db_path: Path
    user_agent: str
    delay_min: float
    delay_max: float
    timezone: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_starttls: bool
    imap_host: str
    imap_port: int
    imap_user: str
    imap_password: str
    daily_limit: int
    overpass_url: str


def _clamp_delay(raw: str, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = default
    return min(5.0, max(2.0, value))


def _flag(raw: str, default: bool = True) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "да"}


def load_settings() -> Settings:
    load_dotenv()
    delay_min = _clamp_delay(os.getenv("ASIMO_REQUEST_DELAY_MIN", "2"), 2.0)
    delay_max = _clamp_delay(os.getenv("ASIMO_REQUEST_DELAY_MAX", "5"), 5.0)
    if delay_max < delay_min:
        delay_max = delay_min
    try:
        daily = int(os.getenv("ASIMO_DAILY_LIMIT", "30"))
    except ValueError:
        daily = 30
    if daily < 1:
        daily = 1
    return Settings(
        db_path=Path(os.getenv("ASIMO_DB_PATH", "data/outreach.db")),
        user_agent=os.getenv(
            "ASIMO_USER_AGENT",
            "AsimoOutreachBot/1.0 (+https://asimo.by; mailto:info@asimo.by)",
        ),
        delay_min=delay_min,
        delay_max=delay_max,
        timezone=os.getenv("ASIMO_TZ", "Europe/Minsk"),
        llm_api_key=os.getenv("ASIMO_LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv("ASIMO_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        llm_model=os.getenv("ASIMO_LLM_MODEL", "gpt-4o-mini").strip(),
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=int(os.getenv("SMTP_PORT", "587") or "587"),
        smtp_user=os.getenv("SMTP_USER", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_from=os.getenv("SMTP_FROM", "info@asimo.by").strip(),
        smtp_starttls=_flag(os.getenv("SMTP_STARTTLS", "true")),
        imap_host=os.getenv("IMAP_HOST", "").strip(),
        imap_port=int(os.getenv("IMAP_PORT", "993") or "993"),
        imap_user=os.getenv("IMAP_USER", "").strip(),
        imap_password=os.getenv("IMAP_PASSWORD", ""),
        daily_limit=daily,
        overpass_url=os.getenv(
            "OVERPASS_URL", "https://overpass-api.de/api/interpreter"
        ).strip(),
    )
