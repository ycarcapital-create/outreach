"""Извлечение общих ящиков компании: синтаксис, роль, MX, дубли."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from typing import Callable

import dns.exception
import dns.resolver

# Служебные локальные части. Личные имена сюда не входят.
ROLE_LOCALS = frozenset(
    {
        "info",
        "sales",
        "sale",
        "office",
        "hello",
        "contact",
        "contacts",
        "mail",
        "email",
        "inbox",
        "support",
        "help",
        "zakaz",
        "zakazy",
        "order",
        "orders",
        "reception",
        "marketing",
        "pr",
        "press",
        "booking",
        "secretary",
        "opt",
        "shop",
        "store",
        "service",
        "services",
        "admin",
        "partner",
        "partners",
        "cooperation",
        "welcome",
        "enquiry",
        "enquiries",
        "frontdesk",
        "desk",
        "appointment",
        "appointments",
        "clinic",
        "school",
        "edu",
        "education",
        "salon",
        "beauty",
        "med",
        "rent",
        "rental",
        "arenda",
        "prodazhi",
        "registratura",
        "reklama",
        "priem",
        "priemnaya",
        "client",
        "clients",
    }
)

ROLE_PRIORITY = (
    "info",
    "sales",
    "office",
    "contact",
    "hello",
    "zakaz",
    "order",
    "reception",
    "booking",
    "support",
)

# Технические адреса, на которые нельзя писать, даже если они «общие».
_BLOCKED_LOCALS = frozenset(
    {
        "noreply",
        "no-reply",
        "no_reply",
        "donotreply",
        "do-not-reply",
        "bounce",
        "mailer-daemon",
        "postmaster",
    }
)

_TAG_BLOCK = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1>")
_COMMENT = re.compile(r"(?is)<!--.*?-->")
_MAILTO = re.compile(r"(?i)mailto:([^?\"'\s<>]+)")
# Локальная часть — латиница (служебные ящики). Домен может быть кириллическим (.бел, .рф).
_EMAIL = re.compile(
    r"(?i)(?<![a-z0-9._%+-])"
    r"([a-z0-9](?:[a-z0-9._%+-]{0,62}[a-z0-9])?"
    r"@(?:[a-z0-9\u0400-\u04ff](?:[a-z0-9\u0400-\u04ff-]{0,61}[a-z0-9\u0400-\u04ff])?\.)+"
    r"[a-z0-9\u0400-\u04ff]{2,})"
)
_LOCAL_ASCII = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?|[A-Za-z0-9]")
_DOMAIN_ASCII = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
)

MxLookup = Callable[[str], bool]


@dataclass
class ExtractReport:
    emails: list[str] = field(default_factory=list)
    skipped_personal: int = 0
    skipped_syntax: int = 0
    skipped_mx: int = 0
    duplicates: int = 0


def syntax_ok(email: str) -> bool:
    if email.count("@") != 1:
        return False
    local, domain = email.split("@")
    if not local or not domain or len(local) > 64 or len(domain) > 255:
        return False
    if ".." in local or ".." in domain:
        return False
    if local.startswith(".") or local.endswith(".") or domain.startswith(".") or domain.endswith("."):
        return False
    if "+" in local:
        return False
    if not _LOCAL_ASCII.fullmatch(local):
        return False
    try:
        domain_ascii = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return False
    if not _DOMAIN_ASCII.fullmatch(domain_ascii):
        return False
    tld = domain_ascii.rsplit(".", 1)[-1].lower()
    if tld.startswith("xn--"):
        if len(tld) <= 4:
            return False
    elif len(tld) < 2 or not tld.isalpha():
        return False
    if domain_ascii.lower() in {"localhost", "local"}:
        return False
    return True


def is_blocked_address(email: str) -> bool:
    """Технические ящики, на которые писать нельзя."""
    local = email.split("@", 1)[0].lower()
    base = local.split(".", 1)[0].split("-", 1)[0].split("_", 1)[0]
    return local in _BLOCKED_LOCALS or base in _BLOCKED_LOCALS


def is_role_address(email: str) -> bool:
    local = email.split("@", 1)[0].lower()
    if is_blocked_address(email):
        return False
    if local in ROLE_LOCALS:
        return True
    for role in ROLE_LOCALS:
        for sep in (".", "-", "_"):
            if local.startswith(role + sep) and len(local) > len(role) + 1:
                return True
    return False


def mx_exists(domain: str, *, resolver: dns.resolver.Resolver | None = None) -> bool:
    lookup = resolver or dns.resolver.Resolver()
    lookup.lifetime = 5
    try:
        answers = lookup.resolve(domain, "MX")
    except (
        dns.resolver.NXDOMAIN,
        dns.resolver.NoAnswer,
        dns.resolver.NoNameservers,
        dns.exception.Timeout,
    ):
        return False
    return len(list(answers)) > 0


def default_mx_lookup(domain: str) -> bool:
    try:
        ascii_domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return False
    if mx_exists(ascii_domain):
        return True  # pragma: allowlist secret
    from asimo_outreach.public_dns import doh_mx_exists

    return doh_mx_exists(ascii_domain)


def email_rank(email: str) -> tuple[int, int, str]:
    local = email.split("@", 1)[0].lower()
    for index, role in enumerate(ROLE_PRIORITY):
        if local == role:
            return (index, 0, email)
        if any(local.startswith(role + sep) for sep in (".", "-", "_")):
            return (index, 1, email)
    return (len(ROLE_PRIORITY), 1, email)


def _clean_token(raw: str) -> str:
    token = unescape(raw).strip().strip(".,;:<>()[]{}\"'")
    token = token.replace("\u200b", "")
    return token.lower()


def visible_markup(html: str) -> str:
    without_blocks = _TAG_BLOCK.sub(" ", html)
    return _COMMENT.sub(" ", without_blocks)


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<[^>]+>", " ", visible_markup(html))
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()[:50_000]


def find_email_tokens(html: str) -> list[str]:
    markup = visible_markup(html)
    found: list[str] = []
    for match in _MAILTO.finditer(markup):
        found.append(_clean_token(match.group(1)))
    text = re.sub(r"(?is)<[^>]+>", " ", markup)
    text = unescape(text)
    for match in _EMAIL.finditer(text):
        found.append(_clean_token(match.group(1)))
    return found


def extract_company_emails(
    pages: list[tuple[str, str]],
    *,
    mx_lookup: MxLookup = default_mx_lookup,
) -> ExtractReport:
    """pages — пары (url, html). Любой опубликованный ящик с синтаксисом и MX, кроме noreply."""
    report = ExtractReport()
    seen: set[str] = set()
    ordered: list[str] = []
    mx_cache: dict[str, bool] = {}

    for _url, html in pages:
        for token in find_email_tokens(html):
            if not token or "@" not in token:
                continue
            if token in seen:
                report.duplicates += 1
                continue
            seen.add(token)
            if not syntax_ok(token):
                report.skipped_syntax += 1
                continue
            if is_blocked_address(token):
                report.skipped_personal += 1
                continue
            domain = token.split("@", 1)[1]
            if domain not in mx_cache:
                mx_cache[domain] = bool(mx_lookup(domain))
            if not mx_cache[domain]:
                report.skipped_mx += 1
                continue
            ordered.append(token)

    report.emails = sorted(ordered, key=email_rank)
    return report
