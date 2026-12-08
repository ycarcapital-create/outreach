import pytest

from asimo_outreach.it_filter import exclusion_reason, is_it_company, normalize_oked, oked_is_it


@pytest.mark.parametrize(
    ("name", "description", "oked", "category"),
    [
        ("ООО СофтЛайн", "внедрение", "", ""),
        ("Веб-студия Пиксель", "", "", ""),
        ("Web Studio North", "", "", ""),
        ("Digital Agency North", "", "", ""),
        ("ИТ-Сервис", "обслуживание", "", "услуги"),
        ("Айти Партнёр", "", "", ""),
        ("Хостинг Центр", "", "", ""),
        ("Системный интегратор Восток", "", "", ""),
        ("1С франчайзи Регион", "", "", ""),
        ("Франчайзи 1С Офис", "", "", ""),
        ("IT Clinic", "приём врачей", "", "Медцентр"),
        ("Студия разработки сайтов", "", "", ""),
        ("Вэб-студыя Код", "", "", ""),
        ("Обычный салон", "разрабатываем программное обеспечение для записи", "", "Салон"),
        ("Ритейл софт", "магазины", "62.01", "ритейл"),
        ("Портал", "", "ОКВЭД 63.11", ""),
        ("Издатель ПО", "", "58.29", ""),
        ("Код 6201", "", "6201", ""),
        ("", "", "", "Разработка программного обеспечения"),
        ("DevOps Lab", "", "", ""),
        ("SaaS платформа", "", "", "software"),
    ],
)
def test_it_companies_are_excluded(name, description, oked, category):
    assert is_it_company(name, description, oked, category)
    assert exclusion_reason(name, description, oked, category)


@pytest.mark.parametrize(
    ("name", "description", "oked", "category"),
    [
        ("Салон красоты Лилия", "стрижка и окрашивание", "", "Салон красоты"),
        ("Автосалон Запад", "продажа автомобилей", "", "Автосалон"),
        ("Медицинский центр Здоровье", "приём терапевта", "", "Медцентр"),
        ("Школа английского языка", "курсы английского", "", "Образование"),
        ("Строительная компания Монолит", "строительство жилых домов", "", "Строительство"),
        ("Барбершоп Север", "мужские стрижки", "", "барбершоп"),
        ("Сеть магазинов Полесье", "продуктовые магазины", "", "ритейл"),
        ("Кафе Двор", "кухня и банкеты", "", "Ресторан"),
        ("Прокат авто Трасса", "посуточная аренда", "", "Аренда авто"),
        ("Химчистка Блеск", "химчистка одежды", "", "Бытовые услуги"),
        ("Интернет-магазин одежды", "доставка одежды", "", "розничная торговля"),
        ("Digital Beauty", "салон маникюра", "", "Салон красоты"),
        ("Кафе Италия", "пицца и паста", "", "Ресторан"),
        ("Столица", "торговый центр", "", "ритейл"),
        ("ПлиткаДом", "магазин плитки", "", "ритейл"),
        ("Магнит", "продукты", "", ""),
        ("Семейная клиника", "it is a family clinic", "", "Медцентр"),
        ("Студия интерьера", "разработка по индивидуальному проекту заказчика", "", "Строительство"),
        ("Новости города", "информационное агентство", "63.91", "СМИ"),
        ("Издательство книг", "печатаем книги", "58.11", "Издательство"),
        ("Застройщик", "", "", "девелопер"),
    ],
)
def test_non_it_companies_stay(name, description, oked, category):
    assert exclusion_reason(name, description, oked, category) is None


def test_oked_normalization_and_section_boundaries():
    assert normalize_oked("ОКЭД 62.01.1") == "62.01.1"
    assert normalize_oked("6312") == "63.12"
    assert oked_is_it("62")
    assert oked_is_it("58.21")
    assert not oked_is_it("58.11")
    assert not oked_is_it("63.91")
    assert not oked_is_it("")
    assert exclusion_reason("Клиника", oked="62.01").startswith("oked:62")


def test_sample_csv_drops_it_companies(tmp_path):
    from asimo_outreach.collect import import_companies, read_company_csv
    from asimo_outreach.db import Database

    rows = read_company_csv("data/sample_companies.csv")
    db = Database(tmp_path / "outreach.db")
    stats = import_companies(db, rows)
    names = {
        row["name"]
        for row in db.conn.execute("SELECT name FROM companies WHERE excluded_reason IS NULL")
    }
    assert stats.skipped_it == 3
    assert stats.inserted == 12
    assert "ООО СофтЛайн" not in names
    assert "Веб-студия Пиксель" not in names
    assert "ИТ-Сервис" not in names
    assert "Салон красоты Лилия" in names
    assert "Интернет-магазин одежды" in names
    assert "Digital Beauty" in names
    again = import_companies(db, rows)
    assert again.updated == 12
    assert again.skipped_it == 3
    assert db.count_active_companies() == 12
    db.close()
