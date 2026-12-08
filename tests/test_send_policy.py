import random
import smtplib
from datetime import date
from email.message import EmailMessage

import pytest

from asimo_outreach.config import Settings
from asimo_outreach.db import Database
from asimo_outreach.send import (
    classify_incoming,
    classify_smtp,
    remaining_quota,
    run_send,
    select_drafts,
)


def _settings() -> Settings:
    return Settings(
        db_path=__import__("pathlib").Path("data/outreach.db"),
        user_agent="AsimoOutreachBot/1.0 (+https://asimo.by; mailto:info@asimo.by)",
        delay_min=2,
        delay_max=5,
        timezone="Europe/Minsk",
        llm_api_key="",
        llm_base_url="https://api.openai.com/v1",
        llm_model="test",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="info@asimo.by",
        smtp_password="secret",
        smtp_from="info@asimo.by",
        smtp_starttls=True,
        imap_host="",
        imap_port=993,
        imap_user="",
        imap_password="",
        daily_limit=30,
        overpass_url="https://overpass.example/interpreter",
    )


class FakeSMTP:
    sent: list[EmailMessage] = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def ehlo(self):
        return None

    def starttls(self):
        return None

    def login(self, user, password):
        assert password == "secret"

    def send_message(self, message):
        if str(message["To"]).endswith("@missing.example.com"):
            raise smtplib.SMTPRecipientsRefused({message["To"]: (550, b"user unknown")})
        FakeSMTP.sent.append(message)


def _company(db: Database, *, name: str, email: str, industry: str = "beauty") -> int:
    company_id = db.insert_company(
        {
            "dedupe_key": f"web:{email.split('@')[1]}",
            "name": name,
            "website": f"https://{email.split('@')[1]}",
            "city": "Минск",
            "country": "BY",
            "industry": industry,
            "source": "test",
            "description": "",
            "oked": "",
            "category": "",
        }
    )
    db.add_email(company_id, email, f"https://{email.split('@')[1]}/")
    draft_id = db.add_draft(
        {
            "company_id": company_id,
            "email": email,
            "subject": "Тест",
            "body": "Тестовое письмо для отправки. https://asimo.by",
            "word_count": 4,
            "solution_ids": "[]",
        }
    )
    return draft_id


def _approve(db: Database, draft_id: int) -> None:
    draft = db.get_draft(draft_id)
    db.update_draft_review(
        draft_id,
        status="approved",
        subject=draft["subject"],
        body=draft["body"],
        word_count=draft["word_count"],
    )


def test_select_drafts_keeps_only_fresh_approved_within_quota():
    drafts = [
        {"id": 1, "status": "approved", "email": "info@a.example", "excluded_reason": None},
        {"id": 2, "status": "rejected", "email": "info@b.example", "excluded_reason": None},
        {"id": 3, "status": "approved", "email": "info@a.example", "excluded_reason": None},
        {"id": 4, "status": "approved", "email": "sales@c.example", "excluded_reason": None},
        {"id": 5, "status": "approved", "email": "info@d.example", "excluded_reason": "oked:62"},
    ]
    chosen = select_drafts(
        drafts,
        suppressed={"sales@c.example"},
        already_sent=set(),
        quota=10,
    )
    assert [row["id"] for row in chosen] == [1]
    again = select_drafts(
        drafts,
        suppressed=set(),
        already_sent={"Info@A.example"},
        quota=10,
    )
    assert [row["id"] for row in again] == [4]
    assert select_drafts(drafts, suppressed=set(), already_sent=set(), quota=0) == []
    assert remaining_quota(25, 30) == 5
    assert remaining_quota(30, 30) == 0


def test_smtp_policy_is_not_a_hard_bounce():
    assert classify_smtp(550, "user unknown") == "hard_bounce"
    assert classify_smtp(550, "message rejected as spam") == "soft"
    assert classify_smtp(450, "greylist try again") == "soft"
    assert classify_smtp(552, "mailbox full") == "soft"


def test_unsubscribe_ignores_quoted_footer_and_bounce_wins():
    own = "info@asimo.by"
    unsub = """From: Salon <info@one.example.com>
Subject: Re: идея
Content-Type: text/plain; charset=utf-8

Отписка
""".encode()
    assert classify_incoming(unsub, own_address=own) == ("unsubscribe", "info@one.example.com")

    interested = """From: Salon <info@keep.example.com>
Subject: Re: идея
Content-Type: text/plain; charset=utf-8

Да, давайте обсудим сценарий на следующей неделе, нам это интересно.

-----Original Message-----
Если вы не хотите получать письма, ответьте словом отписка.
""".encode()
    assert classify_incoming(interested, own_address=own) is None

    bounce = """From: Mailer <mailer-daemon@example.com>
Subject: Undelivered Mail
Content-Type: multipart/report; report-type=delivery-status; boundary=bbb

--bbb
Content-Type: message/delivery-status

Final-Recipient: rfc822; info@two.example.com
Action: failed
Status: 5.1.1

--bbb
Content-Type: text/plain; charset=utf-8

Отписка

--bbb--
""".encode()
    assert classify_incoming(bounce, own_address=own) == ("bounce", "info@two.example.com")


def test_send_only_approved_with_pause_footer_limit_and_bounce(tmp_path):
    FakeSMTP.sent = []
    db = Database(tmp_path / "outreach.db")
    keep = _company(db, name="Клиника", email="info@keep.example.com")
    missing = _company(db, name="Кафе", email="info@missing.example.com", industry="horeca")
    limited = _company(db, name="Барбер", email="info@later.example.com")
    rejected = _company(db, name="Салон", email="info@no.example.com")
    _approve(db, keep)
    _approve(db, missing)
    _approve(db, limited)
    draft = db.get_draft(rejected)
    db.update_draft_review(
        rejected,
        status="rejected",
        subject=draft["subject"],
        body=draft["body"],
        word_count=draft["word_count"],
    )
    # Уже отправленное сегодня занимает дневной лимит.
    filler = _company(db, name="Архив", email="info@old.example.com")
    db.mark_sent(filler, "info@old.example.com", date(2026, 12, 8), "<old@asimo.by>")

    delays: list[float] = []
    stats = run_send(
        db,
        _settings(),
        limit=3,
        today=date(2026, 12, 8),
        sleeper=delays.append,
        rng=random.Random(1),
        smtp_factory=FakeSMTP,
        mailbox_reader=lambda: [],
        mx_lookup=lambda domain: True,
    )
    assert stats.sent == 1
    assert stats.bounced == 1
    assert [str(message["To"]) for message in FakeSMTP.sent] == ["info@keep.example.com"]
    body = FakeSMTP.sent[0].get_content()
    assert "отписка" in body
    assert "asimo.by" in body
    assert "secret" not in body
    assert delays and all(60 <= item <= 180 for item in delays)
    assert db.get_draft(keep)["status"] == "sent"
    assert db.get_draft(missing)["status"] == "bounced"
    assert "info@missing.example.com" in db.suppressed_emails()
    assert db.get_draft(limited)["status"] == "approved"

    again = run_send(
        db,
        _settings(),
        limit=30,
        today=date(2026, 12, 8),
        sleeper=delays.append,
        rng=random.Random(1),
        smtp_factory=FakeSMTP,
        mailbox_reader=lambda: [
            """From: Salon <info@later.example.com>
Subject: отписка
Content-Type: text/plain; charset=utf-8

Отписка
""".encode()
        ],
        mx_lookup=lambda domain: True,
    )
    assert again.unsubscribed == 1
    assert again.sent == 0
    assert db.get_draft(limited)["status"] == "rejected"
    assert "info@later.example.com" in db.suppressed_emails()
    db.close()


def test_mailbox_failure_stops_before_smtp(tmp_path):
    db = Database(tmp_path / "outreach.db")
    draft_id = _company(db, name="Клиника", email="info@keep.example.com")
    _approve(db, draft_id)
    called = []

    def factory(*args, **kwargs):
        called.append(args)
        return FakeSMTP(*args, **kwargs)

    with pytest.raises(RuntimeError):
        run_send(
            db,
            _settings(),
            limit=30,
            today=date(2026, 12, 8),
            sleeper=lambda seconds: None,
            smtp_factory=factory,
            mailbox_reader=lambda: (_ for _ in ()).throw(ConnectionError("imap")),
            mx_lookup=lambda domain: True,
        )
    assert called == []
    db.close()
