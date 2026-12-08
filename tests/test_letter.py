import json

import pytest

from asimo_outreach.collect import parse_city_token, select_cities
from asimo_outreach.db import Database, export_state, import_state
from asimo_outreach.generate import (
    LetterError,
    count_words,
    pending_companies,
    save_letter,
    validate_letter,
)
from asimo_outreach.industries import DEFAULT_CITIES
from datetime import date

SUBJECT = "Запись, которая не теряется ночью"
BODY = """Здравствуйте!

Пишем из ASIMO, asimo.by. Смотрим на открытое описание «Лилия» в городе Брест и предлагаем только то, что следует из этого формата.

Сотрудник не успевает отвечать в мессенджерах, когда идёт запись или зал занят. Здесь уместен ассистент, который сам уточняет услугу, время и имя, а готовую заявку оставляет человеку. Ночью и в выходные ответ не пропадает, а утром в работе уже есть понятный запрос, а не пустой чат.

Если это похоже на вашу текущую нагрузку, ответьте на письмо. Покажем, как такой сценарий сесть рядом с тем, как вы общаетесь с клиентами сейчас.

С уважением,
Команда ASIMO
https://asimo.by
info@asimo.by
"""


def test_agent_letter_passes_constraints():
    assert 90 <= count_words(BODY) <= 140
    assert len(SUBJECT) <= 60
    validate_letter(SUBJECT, BODY, allowed_text="Лилия Брест")
    assert "Идея:" not in BODY
    assert "Кейс:" not in BODY


def test_letter_rejects_price_and_unknown_numbers():
    priced = BODY.replace("утром", "со скидкой 10%")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, priced, allowed_text="Лилия Брест")
    numbered = BODY.replace("утром", "через 24 часа")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, numbered, allowed_text="Лилия Брест")


def test_save_letter_is_ready_to_send_without_review(tmp_path):
    db = Database(tmp_path / "outreach.db")
    company_id = db.insert_company(
        {
            "dedupe_key": "web:lilia.example.com",
            "name": "Лилия",
            "website": "https://lilia.example.com",
            "city": "Брест",
            "country": "BY",
            "industry": "beauty",
            "source": "test",
            "description": "запись на стрижку",
            "oked": "",
            "category": "Салон красоты",
        }
    )
    db.add_email(company_id, "info@lilia.example.com", "https://lilia.example.com/")
    db.save_page(company_id, "https://lilia.example.com/", "Салон Лилия в Бресте, запись на стрижку.")
    queue = pending_companies(db, limit=10)
    assert queue[0]["company_id"] == company_id
    assert queue[0]["email"] == "info@lilia.example.com"
    assert "AI-админ" in " ".join(queue[0]["asimo_offers"])
    draft_id = save_letter(db, company_id=company_id, subject=SUBJECT, body=BODY)
    assert db.get_draft(draft_id)["status"] == "approved"
    assert pending_companies(db, limit=10) == []
    db.close()


def test_state_roundtrip_keeps_companies(tmp_path):
    source = Database(tmp_path / "a.db")
    source.insert_company(
        {
            "dedupe_key": "name:лилия|брест|BY",
            "name": "Лилия",
            "website": None,
            "city": "Брест",
            "country": "BY",
            "industry": "beauty",
            "source": "test",
            "description": "",
            "oked": "",
            "category": "",
        }
    )
    payload = export_state(source)
    target = Database(tmp_path / "b.db")
    import_state(target, json.loads(json.dumps(payload)))
    assert target.count_active_companies() == 1
    assert target.conn.execute("SELECT name FROM companies").fetchone()["name"] == "Лилия"
    source.close()
    target.close()


def test_city_list_includes_requested_cities_and_rotates():
    names = [city for city, _country in DEFAULT_CITIES]
    for city in ("Брест", "Гродно", "Гомель", "Могилёв", "Бобруйск", "Санкт-Петербург", "Краснодар"):
        assert city in names
    assert parse_city_token("Бобруйск") == ("Бобруйск", "BY")
    window = select_cities(
        [("А", "BY"), ("Б", "BY"), ("В", "RU"), ("Г", "RU")],
        rotate_daily=True,
        limit=2,
        today=date(2026, 1, 1),
    )
    assert len(window) == 2
    assert window[0] != window[1]
