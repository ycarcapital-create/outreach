"""Отправка только одобренных писем: лимит, паузы, отписка, bounce."""

from __future__ import annotations

import imaplib
import random
import re
import smtplib
import socket
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from email import message_from_bytes
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from asimo_outreach.config import Settings
from asimo_outreach.db import Database
from asimo_outreach.email_extract import default_mx_lookup
from asimo_outreach.generate import count_words, with_unsubscribe
from asimo_outreach.public_dns import connect_host

_POLICY_MARKERS = (
    "spam",
    "blocked",
    "blacklist",
    "block list",
    "greylist",
    "graylist",
    "try again",
    "rate",
    "policy",
    "temporarily",
)
_UNSUB_LINE = re.compile(r"(?i)^(?:отписка|отписаться|unsubscribe|stop)$")
_UNSUB_TOKEN = re.compile(r"(?i)(?<![a-zа-яё])(?:отписка|отписаться|unsubscribe|stop)(?![a-zа-яё])")
_QUOTE_MARKERS = (
    "\n>",
    "-----Original Message-----",
    "-----Исходное сообщение-----",
    "Исходное сообщение",
    "\nОт:",
    "\nFrom:",
)


@dataclass
class SendStats:
    sent: int = 0
    failed: int = 0
    bounced: int = 0
    unsubscribed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    sent_ids: list[int] = field(default_factory=list)


@dataclass
class Delivery:
    ok: bool
    bounced: bool
    code: int | None
    detail: str
    message_id: str


def local_today(tz_name: str) -> date:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = datetime.now().astimezone().tzinfo
    return datetime.now(tz).date()


def remaining_quota(sent_today: int, limit: int) -> int:
    return max(0, limit - max(0, sent_today))


def header_safe(value: str) -> str:
    return re.sub(r"[\r\n]+", " ", value or "").strip()


def classify_smtp(code: int | None, detail: str) -> str:
    text = (detail or "").lower()
    if any(marker in text for marker in _POLICY_MARKERS):
        return "soft"
    if code in {421, 450, 451, 452}:
        return "soft"
    if code in {550, 551, 553, 554}:
        return "hard_bounce"
    return "soft"


def select_drafts(
    drafts: list[dict],
    *,
    suppressed: set[str],
    already_sent: set[str],
    quota: int,
) -> list[dict]:
    if quota <= 0:
        return []
    chosen: list[dict] = []
    seen: set[str] = set()
    blocked = {item.lower() for item in suppressed} | {item.lower() for item in already_sent}
    for draft in drafts:
        if draft.get("excluded_reason"):
            continue
        if draft.get("status") != "approved":
            continue
        email = str(draft["email"]).lower()
        if email in blocked or email in seen:
            continue
        chosen.append(draft)
        seen.add(email)
        if len(chosen) >= quota:
            break
    return chosen


def _decoded(value: str) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, TypeError):
        return value


def _part_text(message) -> str:
    chunks: list[str] = []
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_maintype() == "multipart":
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            chunks.append(payload.decode(charset, errors="replace"))
    else:
        payload = message.get_payload(decode=True)
        if isinstance(payload, bytes):
            charset = message.get_content_charset() or "utf-8"
            chunks.append(payload.decode(charset, errors="replace"))
        elif isinstance(payload, str):
            chunks.append(payload)
    return "\n".join(chunks)


def _fresh_reply(body: str) -> str:
    cut = len(body)
    for marker in _QUOTE_MARKERS:
        index = body.find(marker)
        if index != -1:
            cut = min(cut, index)
    return body[:cut]


def unsubscribe_requested(subject: str, body: str) -> bool:
    if _UNSUB_TOKEN.search(subject) and count_words(subject) <= 6:
        return True
    fresh = _fresh_reply(body)
    for line in fresh.splitlines():
        if _UNSUB_LINE.fullmatch(line.strip(" .!")):
            return True
    compact = re.sub(r"\s+", " ", fresh).strip()
    return count_words(compact) <= 8 and bool(_UNSUB_TOKEN.search(compact))


def classify_incoming(raw: bytes, *, own_address: str) -> tuple[str, str] | None:
    message = message_from_bytes(raw)
    subject = _decoded(message.get("subject") or "")
    body = _part_text(message)
    header_lines = []
    for part in message.walk():
        for key in ("final-recipient", "x-failed-recipients", "action", "status"):
            value = part.get(key)
            if value:
                header_lines.append(f"{key}: {value}")
    blob = "\n".join([*header_lines, subject, body])
    content_type = (message.get_content_type() or "").lower()
    lowered = blob.lower()
    is_dsn = (
        content_type.startswith("multipart/report")
        or "message/delivery-status" in lowered
        or "final-recipient:" in lowered
        or "x-failed-recipients:" in lowered
    )
    if is_dsn:
        match = re.search(r"(?i)final-recipient:\s*rfc822;\s*<?([^>\s,;]+)>?", blob)
        if not match:
            match = re.search(r"(?i)x-failed-recipients:\s*<?([^>\s,;]+)>?", blob)
        if not match:
            return None
        return ("bounce", match.group(1).strip().lower().rstrip("."))
    sender = parseaddr(message.get("from") or "")[1].lower()
    if not sender or sender == (own_address or "").lower():
        return None
    if unsubscribe_requested(subject, body):
        return ("unsubscribe", sender)
    return None


def message_ids(raw: bytes) -> list[str]:
    message = message_from_bytes(raw)
    found: list[str] = []
    for header in ("in-reply-to", "references"):
        value = message.get(header) or ""
        found.extend(re.findall(r"<[^>]+>", value))
    return found


def apply_incoming(db: Database, raw: bytes, *, own_address: str) -> str | None:
    event = classify_incoming(raw, own_address=own_address)
    if event is None:
        return None
    kind, email = event
    db.suppress(email, kind)
    for mid in message_ids(raw):
        row = db.conn.execute("SELECT email FROM drafts WHERE message_id = ?", (mid,)).fetchone()
        if row and row["email"] != email:
            db.suppress(row["email"], kind, detail=email)
    return kind


def read_imap(settings: Settings) -> list[bytes]:
    box = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port)
    blobs: list[bytes] = []
    try:
        box.login(settings.imap_user, settings.imap_password)
        box.select("INBOX")
        status, data = box.search(None, "UNSEEN")
        if status != "OK" or not data or not data[0]:
            return []
        for uid in data[0].split()[:100]:
            fetched_status, fetched = box.fetch(uid, "(RFC822)")
            if fetched_status != "OK":
                continue
            for part in fetched:
                if isinstance(part, tuple) and part[1]:
                    blobs.append(part[1])
            box.store(uid, "+FLAGS", "\\Seen")
        return blobs
    finally:
        try:
            box.logout()
        except imaplib.IMAP4.error:
            pass


def build_outgoing(settings: Settings, recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    sender = header_safe(settings.smtp_from)
    message["From"] = sender
    message["To"] = header_safe(recipient)
    message["Subject"] = header_safe(subject)
    message["Reply-To"] = sender
    domain = sender.split("@")[-1].strip("> ") or "asimo.by"
    message["Message-ID"] = make_msgid(domain=domain)
    message["List-Unsubscribe"] = f"<mailto:{sender}?subject=unsubscribe>"
    message.set_content(with_unsubscribe(body), subtype="plain", charset="utf-8")
    return message


class PublicSMTP(smtplib.SMTP):
    """Подключается к публичному A, а TLS-имя оставляет равным SMTP_HOST."""

    def _get_socket(self, host, port, timeout):
        target = connect_host(host)
        if self.debuglevel > 0:
            self._print_debug("connect: to", (target, port), self.source_address)
        return socket.create_connection((target, port), timeout, self.source_address)


def deliver(settings: Settings, message: EmailMessage, smtp_factory) -> Delivery:
    message_id = str(message["Message-ID"])
    try:
        with smtp_factory(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
            smtp.ehlo()
            if settings.smtp_starttls:
                smtp.starttls()
                smtp.ehlo()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
    except smtplib.SMTPRecipientsRefused as exc:
        code, detail = next(iter(exc.recipients.values()))
        text = detail.decode("utf-8", errors="replace") if isinstance(detail, bytes) else str(detail)
        bounced = classify_smtp(int(code), text) == "hard_bounce"
        return Delivery(False, bounced, int(code), text, message_id)
    except smtplib.SMTPResponseException as exc:
        text = exc.smtp_error.decode("utf-8", errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        bounced = classify_smtp(int(exc.smtp_code), text) == "hard_bounce"
        return Delivery(False, bounced, int(exc.smtp_code), text, message_id)
    except OSError as exc:
        return Delivery(False, False, None, exc.__class__.__name__, message_id)
    return Delivery(True, False, 250, "", message_id)


def run_send(
    db: Database,
    settings: Settings,
    *,
    limit: int,
    today: date | None = None,
    sleeper=time.sleep,
    rng: random.Random | None = None,
    smtp_factory=PublicSMTP,
    mailbox_reader=None,
    mx_lookup=default_mx_lookup,
) -> SendStats:
    if limit < 1:
        raise ValueError("лимит должен быть больше нуля")
    if not settings.smtp_host or not settings.smtp_from:
        raise RuntimeError("задайте SMTP_HOST и SMTP_FROM в .env")
    stats = SendStats()
    reader = mailbox_reader
    if reader is None and settings.imap_host:
        reader = lambda: read_imap(settings)  # noqa: E731
    if reader is not None:
        try:
            incoming = list(reader())
        except Exception as exc:
            raise RuntimeError("почта с ответами недоступна, отправка остановлена") from exc
        for raw in incoming:
            kind = apply_incoming(db, raw, own_address=settings.smtp_from)
            if kind == "unsubscribe":
                stats.unsubscribed += 1
            elif kind == "bounce":
                stats.bounced += 1
    day = today or local_today(settings.timezone)
    quota = remaining_quota(db.count_sent_on(day), limit)
    drafts = [dict(row) for row in db.approved_drafts()]
    selected = select_drafts(
        drafts,
        suppressed=db.suppressed_emails(),
        already_sent=db.sent_emails(),
        quota=quota,
    )
    stats.skipped = max(0, len(drafts) - len(selected))
    randomizer = rng or random.Random()
    smtp_attempts = 0
    for draft in selected:
        email = str(draft["email"]).lower()
        domain = email.split("@", 1)[1]
        if not mx_lookup(domain):
            db.mark_send_failure(
                int(draft["id"]),
                email,
                day,
                bounced=False,
                code=None,
                detail="нет MX",
            )
            stats.failed += 1
            continue
        if smtp_attempts:
            sleeper(randomizer.uniform(60, 180))
        smtp_attempts += 1
        message = build_outgoing(settings, email, draft["subject"], draft["body"])
        result = deliver(settings, message, smtp_factory)
        if result.ok:
            db.mark_sent(int(draft["id"]), email, day, result.message_id)
            stats.sent += 1
            stats.sent_ids.append(int(draft["id"]))
            continue
        if result.bounced:
            db.mark_send_failure(
                int(draft["id"]),
                email,
                day,
                bounced=True,
                code=result.code,
                detail=result.detail,
            )
            db.suppress(email, "bounce", result.detail)
            stats.bounced += 1
            continue
        db.mark_send_failure(
            int(draft["id"]),
            email,
            day,
            bounced=False,
            code=result.code,
            detail=result.detail,
        )
        stats.failed += 1
    return stats
