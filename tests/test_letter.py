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
from asimo_outreach.sheet_queue import apply_confirmation, mark_in_review, rows_for_sheet
from datetime import date

SUBJECT = "Бесплатный расчёт автоматизации записи"
BODY = """Здравствуйте!

Пишем из ASIMO. У салона «Лилия» в Бресте запись и ответы клиентам держатся на сотрудниках. Когда зал занят, заявка в мессенджере ждёт, пока кто-то освободится.

Для такой записи уместен ИИ-агент: он сам уточняет услугу и удобное время и оставляет администратору готовую заявку. Сотрудник подключается, когда вопрос выходит за обычный сценарий.

Предлагаем бесплатную консультацию по экономической эффективности внедрения ИИ-агентов в этот бизнес. На ней руководитель узнает, сколько стоит автоматизация этих процессов и какую прибыль даст внедрение. Цифры считаем на встрече, в письме их нет.

Ответьте на это письмо или позвоните, и согласуем время консультации.

С уважением,
Команда ASIMO
https://asimo.by
info@asimo.by
+375336968993
"""


def test_agent_letter_passes_constraints():
    assert 90 <= count_words(BODY) <= 140
    assert len(SUBJECT) <= 60
    validate_letter(SUBJECT, BODY, allowed_text="Лилия Брест")
    assert "Идея:" not in BODY
    assert "Кейс:" not in BODY


def test_letter_rejects_price_and_unknown_numbers():
    priced = BODY.replace("готовую заявку", "скидку 10%")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, priced, allowed_text="Лилия Брест")
    numbered = BODY.replace("готовую заявку", "заявку за 24 часа")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, numbered, allowed_text="Лилия Брест")
    with_cost_word = BODY.replace("сколько стоит", "какова стоимость")
    validate_letter(SUBJECT, with_cost_word, allowed_text="Лилия Брест")


def test_letter_requires_consultation_with_cost_and_profit():
    without_offer = BODY.replace("бесплатную консультацию", "короткий созвон")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, without_offer, allowed_text="Лилия Брест")
    without_profit = BODY.replace("прибыль", "пользу")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, without_profit, allowed_text="Лилия Брест")
    without_phone = BODY.replace("+375336968993", "")
    with pytest.raises(LetterError):
        validate_letter(SUBJECT, without_phone, allowed_text="Лилия Брест")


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
    assert db.get_draft(draft_id)["status"] == "draft"
    assert rows_for_sheet(db)[0]["draft_id"] == draft_id
    assert rows_for_sheet(db)[0]["status"] == "на подтверждении"
    assert mark_in_review(db, [draft_id]) == 1
    assert rows_for_sheet(db) == []
    assert apply_confirmation(db, [{"draft_id": draft_id, "status": "подтверждено"}]) == (1, 0)
    assert db.get_draft(draft_id)["status"] == "approved"
    assert pending_companies(db, limit=10) == []
    second_id = db.insert_company(
        {
            "dedupe_key": "web:lilia-2.example.com",
            "name": "Лилия на Московской",
            "website": "https://lilia-2.example.com",
            "city": "Брест",
            "country": "BY",
            "industry": "beauty",
            "source": "test",
            "description": "запись на стрижку",
            "oked": "",
            "category": "Салон красоты",
        }
    )
    db.add_email(second_id, "Info@lilia.example.com", "https://lilia-2.example.com/")
    assert pending_companies(db, limit=10) == []
    with pytest.raises(LetterError):
        save_letter(db, company_id=second_id, subject=SUBJECT, body=BODY)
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
