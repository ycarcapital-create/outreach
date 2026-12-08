"""Отрасли, которые собираем, и теги OpenStreetMap для них."""

from __future__ import annotations

INDUSTRIES: dict[str, str] = {
    "retail": "ритейл",
    "horeca": "HoReCa",
    "construction": "девелоперы и стройка",
    "car_sales": "продажа авто",
    "car_rental": "аренда авто",
    "medical": "медцентры",
    "beauty": "салоны красоты",
    "barbershop": "барбершопы",
    "services": "сфера услуг",
    "education": "образование",
}

# Больницы и общеобразовательные школы сознательно не берём:
# в OSM их слишком много, и это плохой список для холодного письма.
OSM_TAGS: dict[str, list[tuple[str, str]]] = {
    "retail": [
        ("shop", "supermarket"),
        ("shop", "department_store"),
        ("shop", "mall"),
        ("shop", "wholesale"),
    ],
    "horeca": [
        ("amenity", "restaurant"),
        ("amenity", "cafe"),
        ("amenity", "bar"),
        ("amenity", "fast_food"),
    ],
    "construction": [
        ("office", "construction_company"),
        ("industrial", "construction"),
        ("craft", "builder"),
    ],
    "car_sales": [("shop", "car")],
    "car_rental": [("amenity", "car_rental")],
    "medical": [("amenity", "clinic"), ("amenity", "doctors")],
    "beauty": [("shop", "beauty")],
    "barbershop": [("shop", "hairdresser")],
    "services": [
        ("shop", "dry_cleaning"),
        ("shop", "laundry"),
        ("shop", "tailor"),
        ("amenity", "car_wash"),
        ("office", "travel_agent"),
    ],
    "education": [
        ("amenity", "language_school"),
        ("amenity", "training"),
        ("amenity", "college"),
        ("amenity", "university"),
        ("office", "educational_institution"),
    ],
}

COUNTRY_AREA_NAME = {"BY": "Беларусь", "RU": "Россия"}

_BY_CITIES = (
    "Минск",
    "Брест",
    "Гродно",
    "Гомель",
    "Могилёв",
    "Витебск",
    "Бобруйск",
    "Барановичи",
    "Борисов",
    "Пинск",
    "Орша",
    "Мозырь",
    "Лида",
    "Полоцк",
    "Новополоцк",
    "Молодечно",
    "Солигорск",
    "Жлобин",
    "Светлогорск",
    "Речица",
    "Слуцк",
    "Кобрин",
)
_RU_CITIES = (
    "Москва",
    "Санкт-Петербург",
    "Краснодар",
    "Сочи",
    "Казань",
    "Нижний Новгород",
    "Новосибирск",
    "Екатеринбург",
    "Самара",
    "Ростов-на-Дону",
    "Воронеж",
    "Уфа",
    "Красноярск",
    "Пермь",
    "Волгоград",
    "Саратов",
    "Тюмень",
    "Ижевск",
    "Барнаул",
    "Иркутск",
    "Ульяновск",
    "Хабаровск",
    "Ярославль",
    "Владивосток",
    "Томск",
    "Оренбург",
    "Кемерово",
    "Рязань",
    "Астрахань",
    "Пенза",
    "Липецк",
    "Киров",
    "Чебоксары",
    "Тула",
    "Калининград",
    "Курск",
    "Ставрополь",
    "Тверь",
    "Брянск",
    "Белгород",
    "Сургут",
    "Челябинск",
    "Омск",
    "Тольятти",
)

KNOWN_CITIES: dict[str, str] = {name.lower(): "BY" for name in _BY_CITIES}
KNOWN_CITIES.update({name.lower(): "RU" for name in _RU_CITIES})
KNOWN_CITIES["могилев"] = "BY"
KNOWN_CITIES["петербург"] = "RU"

DEFAULT_CITIES: list[tuple[str, str]] = [(name, "BY") for name in _BY_CITIES] + [
    (name, "RU") for name in _RU_CITIES
]

_LABEL_TO_KEY = {label.lower(): key for key, label in INDUSTRIES.items()}


def industry_key(value: str) -> str | None:
    raw = value.strip().lower()
    if raw in INDUSTRIES:
        return raw
    return _LABEL_TO_KEY.get(raw)
