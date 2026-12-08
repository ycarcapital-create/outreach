import pytest

from asimo_outreach.generate import (
    build_letter,
    count_words,
    idea_is_safe,
    validate_letter,
    with_unsubscribe,
)
from asimo_outreach.industries import INDUSTRIES
from asimo_outreach.solutions import SOLUTIONS, default_solutions


@pytest.mark.parametrize("industry", list(INDUSTRIES))
@pytest.mark.parametrize(
    ("name", "city"),
    [
        ("Лилия", "Брест"),
        ("Один два три четыре пять шесть семь восемь", "Нижний Новгород"),
    ],
)
def test_letter_length_subject_and_no_price(industry, name, city):
    letter = build_letter(
        name=name,
        city=city,
        industry=industry,
        solution_ids=default_solutions(industry),
    )
    assert 90 <= letter.word_count <= 140
    assert letter.word_count == count_words(letter.body)
    assert len(letter.subject) <= 60
    assert "\n" not in letter.subject
    validate_letter(letter.subject, letter.body)
    assert "https://asimo.by" in letter.body
    assert "info@asimo.by" in letter.body
    assert letter.body.count("Идея:") == 1
    assert letter.body.count("Кейс:") == 1
    assert name.split()[0] in letter.body


def test_subjects_are_short_and_catalog_has_no_prices():
    for meta in SOLUTIONS.values():
        assert len(str(meta["subject"])) <= 60
        validate_letter(str(meta["subject"]), build_letter(
            name="Лилия",
            city="Минск",
            industry=next(iter(meta["fits"])),
            solution_ids=[next(sid for sid, item in SOLUTIONS.items() if item is meta)],
        ).body)


def test_unsafe_idea_is_not_inserted():
    assert not idea_is_safe("Дадим скидку 10% и цену 50 руб за запуск сценария для вашей сети.")
    assert not idea_is_safe("Подключить 24 ассистента на все каналы компании уже завтра утром.")
    safe = (
        "Подключить ассистента, который отвечает на заявки круглосуточно "
        "и передаёт диалог сотруднику, когда вопрос требует живого человека в салоне."
    )
    assert idea_is_safe(safe)
    letter = build_letter(
        name="Лилия",
        city="Минск",
        industry="beauty",
        solution_ids=["ai_admin"],
        idea_override="Цена 100 руб и скидка постоянным клиентам вашей сети сегодня.",
    )
    assert "руб" not in letter.body.lower()
    assert "скидк" not in letter.body.lower()
    assert safe not in letter.body
    sent = with_unsubscribe(letter.body)
    assert "отписка" in sent
    assert count_words(letter.body) == letter.word_count
