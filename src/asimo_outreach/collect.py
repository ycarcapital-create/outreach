"""Сбор компаний: CSV и открытые точки OpenStreetMap. IT отсекается."""

from __future__ import annotations

import csv
import json
import random
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Callable
from urllib.parse import urlparse

import httpx

from asimo_outreach.db import Database
from asimo_outreach.industries import (
    COUNTRY_AREA_NAME,
    DEFAULT_CITIES,
    INDUSTRIES,
    KNOWN_CITIES,
    OSM_TAGS,
    industry_key,
)
from asimo_outreach.it_filter import exclusion_reason
from asimo_outreach.email_extract import default_mx_lookup, is_blocked_address, syntax_ok
from asimo_outreach.net import normalize_website

_CITY_RE = re.compile(r"^[0-9A-Za-zА-Яа-яЁёІіЎў.\-\s]{2,80}$")
_BARBER_RE = re.compile(r"(?i)барбер|barber")
_OSM_KEY_RE = re.compile(r"^[a-z0-9:_]+$")
_OSM_VALUE_RE = re.compile(r"^[a-z0-9_]+$")


@dataclass
class ImportStats:
    inserted: int = 0
    updated: int = 0
    skipped_it: int = 0
    excluded: int = 0
    skipped_invalid: int = 0
    errors: list[str] = field(default_factory=list)

    def add(self, outcome: str) -> None:
        if outcome == "inserted":
            self.inserted += 1
        elif outcome == "updated":
            self.updated += 1
        elif outcome == "skipped_it":
            self.skipped_it += 1
        elif outcome == "excluded":
            self.excluded += 1
        else:
            self.skipped_invalid += 1


def normalize_country(value: str) -> str | None:
    raw = (value or "").strip().lower().replace("ё", "е")
    if raw in {"by", "belarus", "беларусь", "белоруссия", "рб"}:
        return "BY"
    if raw in {"ru", "russia", "россия", "рф"}:
        return "RU"
    return None


def parse_city_token(token: str) -> tuple[str, str]:
    raw = token.strip()
    if not raw:
        raise ValueError("пустое название города")
    if ":" in raw:
        city, country_raw = raw.rsplit(":", 1)
        city = city.strip()
        country = normalize_country(country_raw)
        if not country or not _CITY_RE.fullmatch(city):
            raise ValueError(f"город нужно указать как «Минск» или «Город:BY»: {token}")
        return city, country
    if not _CITY_RE.fullmatch(raw):
        raise ValueError(f"недопустимое название города: {token}")
    country = KNOWN_CITIES.get(raw.lower()) or KNOWN_CITIES.get(raw.lower().replace("ё", "е"))
    if not country:
        raise ValueError(f"для города {raw} укажите страну: {raw}:BY или {raw}:RU")
    return raw, country


def quote_osm_name(value: str) -> str:
    if not _CITY_RE.fullmatch(value.strip()):
        raise ValueError(f"недопустимое название для запроса: {value}")
    return value.strip()


def name_key(name: str, city: str, country: str) -> str:
    collapsed = re.sub(r"\s+", " ", name.strip().lower())
    return f"name:{collapsed}|{city.strip().lower()}|{country}"


def web_key(website: str) -> str | None:
    parsed = urlparse(website)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not host:
        return None
    return f"web:{host}"


def industry_for_place(industry: str, name: str) -> str:
    """Парикмахерские в OSM часто не барбершопы. Барбер определяем по названию."""
    if industry == "barbershop" and not _BARBER_RE.search(name):
        return "beauty"
    return industry


def format_bbox(bbox: tuple[float, float, float, float]) -> str:
    south, west, north, east = (float(value) for value in bbox)
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("некорректная рамка города")
    return f"({south:.6f},{west:.6f},{north:.6f},{east:.6f})"


def lookup_city_bbox(
    city: str,
    country: str,
    *,
    client: httpx.Client,
    user_agent: str,
) -> tuple[float, float, float, float]:
    """Рамка города. Поиск по области administrative в OSM не находит многие города РФ."""
    city_name = quote_osm_name(city)
    country_name = COUNTRY_AREA_NAME[country]
    response = client.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": f"{city_name}, {country_name}", "format": "jsonv2", "limit": 1},
        headers={"User-Agent": user_agent, "Accept": "application/json"},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or not payload:
        raise ValueError(f"нет рамки для {city_name}")
    box = payload[0].get("boundingbox") or []
    if len(box) != 4:
        raise ValueError(f"нет рамки для {city_name}")
    south, north, west, east = (float(item) for item in box)
    format_bbox((south, west, north, east))
    return south, west, north, east


def build_overpass_query(
    city: str,
    country: str,
    tags: list[tuple[str, str]],
    limit: int,
    *,
    bbox: tuple[float, float, float, float],
) -> str:
    quote_osm_name(city)
    if country not in COUNTRY_AREA_NAME:
        raise KeyError(country)
    box = format_bbox(bbox)
    lines: list[str] = []
    # В лимит попадают точки, где уже есть сайт или почта. Иначе слот занимает точка без контакта.
    for key, value in tags:
        if not _OSM_KEY_RE.fullmatch(key) or not _OSM_VALUE_RE.fullmatch(value):
            raise ValueError(f"некорректный тег OSM: {key}={value}")
        for contact in ("website", "contact:website", "email", "contact:email"):
            lines.append(f'nwr["{key}"="{value}"]["{contact}"]{box};')
    bounded = max(1, min(int(limit), 50))
    inner = "\n".join(lines)
    return (
        "[out:json][timeout:25];\n"
        "(\n"
        f"{inner}\n"
        ");\n"
        f"out tags center {bounded};\n"
    )


def rows_from_overpass(payload: dict, *, city: str, country: str, industry: str) -> list[dict]:
    rows: list[dict] = []
    for element in payload.get("elements") or []:
        tags = element.get("tags") or {}
        name = str(tags.get("name") or tags.get("brand") or "").strip()
        if not name:
            continue
        website_raw = ""
        for key in ("website", "contact:website", "url", "contact:url"):
            if tags.get(key):
                website_raw = str(tags[key])
                break
        matched = [
            f"{key}={value}"
            for key, value in OSM_TAGS.get(industry, [])
            if tags.get(key) == value
        ]
        resolved = industry_for_place(industry, name)
        rows.append(
            {
                "name": name,
                "website": normalize_website(website_raw) or "",
                "city": city,
                "country": country,
                "industry": resolved,
                "source": "openstreetmap",
                "description": str(tags.get("description") or "").strip(),
                "oked": "",
                "category": matched[0] if matched else industry,
                "emails": osm_emails(tags),
            }
        )
    return rows


def osm_emails(tags: dict) -> list[str]:
    """Почта из карточки OSM, даже если сайта нет."""
    found: list[str] = []
    seen: set[str] = set()
    for key in ("email", "contact:email", "contact:mail"):
        raw = str(tags.get(key) or "")
        for part in re.split(r"[\s,;]+", raw):
            token = part.strip().lower().strip("<>\"'")
            if not token or token in seen:
                continue
            seen.add(token)
            if syntax_ok(token) and not is_blocked_address(token):
                found.append(token)
    return found


def _store_row(db: Database, row: dict) -> str:
    name = re.sub(r"\s+", " ", (row.get("name") or "")).strip()
    country = normalize_country(str(row.get("country") or ""))
    industry = industry_key(str(row.get("industry") or ""))
    if not name or not country or not industry:
        return "invalid"
    website = normalize_website(str(row.get("website") or "")) or ""
    city = re.sub(r"\s+", " ", str(row.get("city") or "")).strip()
    payload = {
        "name": name,
        "website": website or None,
        "city": city,
        "country": country,
        "industry": industry,
        "source": (row.get("source") or "import").strip() or "import",
        "description": str(row.get("description") or "").strip(),
        "oked": str(row.get("oked") or "").strip(),
        "category": str(row.get("category") or "").strip(),
    }
    reason = exclusion_reason(
        payload["name"],
        payload["description"],
        payload["oked"],
        payload["category"],
    )
    key = web_key(website) if website else name_key(name, city, country)
    by_name = db.get_company_by_key(name_key(name, city, country))
    by_web = db.get_company_by_key(key) if website else None
    existing = by_web or by_name
    if reason:
        if existing and not existing["excluded_reason"]:
            db.exclude_company(int(existing["id"]), reason)
            return "excluded"
        return "skipped_it"
    payload["dedupe_key"] = key or name_key(name, city, country)
    try:
        if existing:
            company_id = int(existing["id"])
            db.update_company(company_id, payload, excluded_reason=None)
            outcome = "updated"
        else:
            company_id = db.insert_company(payload)
            outcome = "inserted"
        _save_osm_emails(db, company_id, row.get("emails") or [])
        return outcome
    except sqlite3.IntegrityError:
        return "invalid"


def _save_osm_emails(db: Database, company_id: int, emails: list[str]) -> None:
    for email in emails:
        if not syntax_ok(email) or is_blocked_address(email):
            continue
        domain = email.split("@", 1)[1]
        if not default_mx_lookup(domain):
            continue
        db.add_email(company_id, email, "openstreetmap")


def import_companies(db: Database, rows: list[dict]) -> ImportStats:
    stats = ImportStats()
    for row in rows:
        stats.add(_store_row(db, row))
    return stats


def read_company_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(handle, dialect=dialect)
        if not reader.fieldnames:
            raise ValueError("в CSV нет заголовка")
        rows: list[dict] = []
        for raw in reader:
            item = {(key or "").strip().lower(): (value or "").strip() for key, value in raw.items()}
            rows.append(item)
        return rows


def select_cities(
    cities: list[tuple[str, str]],
    *,
    offset: int = 0,
    limit: int | None = None,
    rotate_daily: bool = False,
    today: date | None = None,
) -> list[tuple[str, str]]:
    """Срез списка городов. При rotate_daily каждый день берётся следующее окно."""
    if not cities:
        return []
    if rotate_daily:
        size = 8 if limit is None else limit
        size = max(1, min(size, len(cities)))
        start = ((today or date.today()).toordinal() + max(0, offset)) % len(cities)
        return [cities[(start + index) % len(cities)] for index in range(size)]
    start = max(0, offset)
    if limit is None:
        return cities[start:]
    return cities[start : start + max(0, limit)]


def collect_osm(
    db: Database,
    *,
    cities: list[tuple[str, str]] | None = None,
    industries: list[str] | None = None,
    max_per_query: int = 15,
    overpass_url: str,
    user_agent: str,
    delay_min: float,
    delay_max: float,
    client: httpx.Client | None = None,
    sleeper: Callable[[float], None] = __import__("time").sleep,
    rng: random.Random | None = None,
) -> ImportStats:
    chosen = cities or list(DEFAULT_CITIES)
    selected = industries or list(INDUSTRIES)
    unknown = [item for item in selected if item not in INDUSTRIES]
    if unknown:
        raise ValueError("неизвестные отрасли: " + ", ".join(unknown))
    stats = ImportStats()
    owns_client = client is None
    http = client or httpx.Client(timeout=90)
    randomizer = rng or random.Random()
    first = True
    try:
        for city, country in chosen:
            if not first:
                sleeper(randomizer.uniform(delay_min, delay_max))
            first = False
            try:
                bbox = lookup_city_bbox(city, country, client=http, user_agent=user_agent)
            except (httpx.HTTPError, json.JSONDecodeError, ValueError, TypeError) as exc:
                stats.errors.append(f"{city}: {exc.__class__.__name__}")
                continue
            for industry in selected:
                if not first:
                    sleeper(randomizer.uniform(delay_min, delay_max))
                first = False
                query = build_overpass_query(
                    city, country, OSM_TAGS[industry], max_per_query, bbox=bbox
                )
                payload = None
                last_error = "HTTPError"
                for attempt in range(4):
                    try:
                        response = http.post(
                            overpass_url,
                            data={"data": query},
                            headers={"User-Agent": user_agent, "Accept": "application/json"},
                        )
                        if response.status_code in {429, 502, 503, 504}:
                            last_error = f"HTTP{response.status_code}"
                            sleeper(min(60.0, 8.0 * (2**attempt)))
                            continue
                        response.raise_for_status()
                        payload = response.json()
                        remark = str(payload.get("remark") or "")
                        if "error" in remark.lower() or "timed out" in remark.lower():
                            last_error = "OverpassRemark"
                            payload = None
                            sleeper(min(60.0, 8.0 * (2**attempt)))
                            continue
                        break
                    except (httpx.HTTPError, json.JSONDecodeError) as exc:
                        last_error = exc.__class__.__name__
                        sleeper(min(60.0, 8.0 * (2**attempt)))
                if payload is None:
                    stats.errors.append(f"{city}/{industry}: {last_error}")
                    continue
                for row in rows_from_overpass(payload, city=city, country=country, industry=industry):
                    stats.add(_store_row(db, row))
    finally:
        if owns_client:
            http.close()
    return stats
