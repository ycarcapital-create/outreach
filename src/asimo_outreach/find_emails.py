"""Обход главной и страниц контактов, сохранение общих email."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from asimo_outreach.db import Database
from asimo_outreach.email_extract import (
    MxLookup,
    default_mx_lookup,
    extract_company_emails,
    html_to_text,
)
from asimo_outreach.net import FetchResult, origin_of

CONTACT_PATHS = ("/", "/contacts", "/kontakty", "/about")


@dataclass
class FindStats:
    companies: int = 0
    pages: int = 0
    blocked: int = 0
    emails: int = 0
    skipped_personal: int = 0
    skipped_syntax: int = 0
    skipped_mx: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)


def page_urls(website: str) -> list[str]:
    origin = origin_of(website).rstrip("/")
    urls: list[str] = []
    for path in CONTACT_PATHS:
        if path == "/":
            urls.append(origin + "/")
        else:
            urls.append(origin + path)
    return urls


def find_company_emails(
    db: Database,
    *,
    fetcher,
    mx_lookup: MxLookup = default_mx_lookup,
    refresh: bool = False,
    limit: int | None = None,
) -> FindStats:
    stats = FindStats()
    companies = db.companies_for_fetch(refresh=refresh)
    if limit is not None:
        companies = companies[: max(0, limit)]
    for company in companies:
        stats.companies += 1
        website = company["website"]
        if not website:
            continue
        host = urlparse(website).hostname or website
        pages: list[tuple[str, str]] = []
        for url in page_urls(website):
            result: FetchResult = fetcher.get(url)
            if result.blocked_by_robots:
                stats.blocked += 1
                continue
            if result.error or not result.text or (result.status and result.status >= 400):
                if result.error:
                    stats.errors.append(f"{host}: {result.error}")
                continue
            stats.pages += 1
            text = html_to_text(result.text)
            db.save_page(int(company["id"]), result.url or url, text)
            pages.append((result.url or url, result.text))
        if not pages:
            continue
        report = extract_company_emails(pages, mx_lookup=mx_lookup)
        stats.skipped_personal += report.skipped_personal
        stats.skipped_syntax += report.skipped_syntax
        stats.skipped_mx += report.skipped_mx
        stats.duplicates += report.duplicates
        for email in report.emails:
            source = pages[0][0]
            if db.add_email(int(company["id"]), email, source):
                stats.emails += 1
            else:
                stats.duplicates += 1
    return stats
