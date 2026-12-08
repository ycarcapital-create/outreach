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

KNOWN_CITIES: dict[str, str] = {
    "минск": "BY",
    "брест": "BY",
    "гомель": "BY",
    "гродно": "BY",
    "витебск": "BY",
    "могилёв": "BY",
    "могилев": "BY",
    "москва": "RU",
    "санкт-петербург": "RU",
    "петербург": "RU",
    "казань": "RU",
    "новосибирск": "RU",
    "екатеринбург": "RU",
    "нижний новгород": "RU",
    "краснодар": "RU",
    "самара": "RU",
    "ростов-на-дону": "RU",
    "воронеж": "RU",
}

DEFAULT_CITIES: list[tuple[str, str]] = [("Минск", "BY"), ("Москва", "RU")]

_LABEL_TO_KEY = {label.lower(): key for key, label in INDUSTRIES.items()}


def industry_key(value: str) -> str | None:
    raw = value.strip().lower()
    if raw in INDUSTRIES:
        return raw
    return _LABEL_TO_KEY.get(raw)
