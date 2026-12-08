"""Отсечение IT-компаний по названию, описанию, категории и ОКЭД/ОКВЭД."""

from __future__ import annotations

import re

# Сильные формулировки. Голое «разработка» не используем: у стройки тоже есть разработка проекта.
_PHRASES = re.compile(
    r"(?:"
    r"информационн\w+\s+технолог"
    r"|інфармацыйн\w+\s+тэхналог"
    r"|программн\w+\s+обеспечен"
    r"|праграмн\w+\s+забеспяч"
    r"|разработк\w+\s+(?:программ|сайт|приложен|мобильн|софт)"
    r"|распрацоўк\w+\s+праграм"
    r"|создани\w+\s+сайт"
    r"|мобильн\w+\s+разработ"
    r"|веб[\s-]?студ"
    r"|вэб[\s-]?студ"
    r"|web[\s-]?studio"
    r"|web[\s-]?development"
    r"|веб[\s-]?разработ"
    r"|software"
    r"|\bсофт"
    r"|\bsaas\b"
    r"|\bdevops\b"
    r"|системн\w+\s+интегратор"
    r"|системн\w+\s+интеграц"
    r"|аутсорс"
    r"|аутстаф"
    r"|кибербезопас"
    r"|информационн\w+\s+безопас"
    r"|хостинг"
    r"|hosting"
    r"|дата[\s-]?центр"
    r"|data[\s-]?center"
    r"|digital[\s-]?агентств"
    r"|digital\s+agency"
    r"|диджитал[\s-]?агентств"
    r"|интернет[\s-]?агентств"
    r"|ремонт\s+компьютер"
    r"|ремонт\s+ноутбук"
    r"|1\s*[cс]\s*франчайз"
    r"|франчайз\w*\s+1\s*[cс]"
    r"|интегратор\s+1\s*[cс]"
    r"|it[\s-]?компани"
    r"|ит[\s-]?компани"
    r"|it[\s-]?услуг"
    r"|ит[\s-]?услуг"
    r"|it[\s-]?company"
    r"|айти"
    r"|айті"
    r")",
    re.IGNORECASE,
)

# Короткий токен IT/ИТ только в названии и категории.
# В описании голое «it» слишком часто означает английское местоимение.
_IT_TOKEN = re.compile(
    r"(?i)(?<![a-zа-яёіїў])(?:it|ит|айти|айті)(?![a-zа-яёіїў])"
)


def _norm(text: str) -> str:
    return text.lower().replace("ё", "е").replace("–", "-").replace("—", "-")


def normalize_oked(raw: str) -> str:
    """Приводит «ОКВЭД 62.01», «6201» и «62.01.1» к виду с точками."""
    if not raw or not str(raw).strip():
        return ""
    parts = re.findall(r"\d+", str(raw))
    if not parts:
        return ""
    if len(parts) >= 2:
        return ".".join(parts[:4])
    digits = parts[0]
    if len(digits) == 2:
        return digits
    if len(digits) == 4:
        return f"{digits[:2]}.{digits[2:]}"
    if len(digits) == 5:
        return f"{digits[:2]}.{digits[2:4]}.{digits[4]}"
    if len(digits) == 6:
        return f"{digits[:2]}.{digits[2:4]}.{digits[4:]}"
    return digits


def oked_is_it(raw: str) -> bool:
    code = normalize_oked(raw)
    if not code:
        return False
    # 62.* — раздел IT. 58.21/58.29 — издание ПО. 63.11/63.12 — хостинг и веб-порталы.
    # 58.11 (книги) и 63.91 (новости) не считаем IT-компанией.
    if code == "62" or code.startswith("62."):
        return True
    if code.startswith("58.21") or code.startswith("58.29"):
        return True
    if code.startswith("63.11") or code.startswith("63.12"):
        return True
    return False


def exclusion_reason(
    name: str = "",
    description: str = "",
    oked: str = "",
    category: str = "",
) -> str | None:
    """Причина исключения или None, если компанию можно оставить.

    Проверяются название, описание, категория и код ОКЭД/ОКВЭД.
    """
    code = normalize_oked(oked)
    if oked_is_it(oked):
        return f"oked:{code}"

    blob = _norm(f"{name}\n{description}\n{category}")
    if _PHRASES.search(blob):
        return "text:it-phrase"

    label = _norm(f"{name}\n{category}")
    if _IT_TOKEN.search(label):
        return "token:it"
    return None


def is_it_company(
    name: str = "",
    description: str = "",
    oked: str = "",
    category: str = "",
) -> bool:
    return exclusion_reason(name, description, oked, category) is not None
