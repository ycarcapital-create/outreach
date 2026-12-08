"""Решения ASIMO и то, каким отраслям они подходят."""

from __future__ import annotations

SOLUTIONS: dict[str, dict[str, object]] = {
    "ai_admin": {
        "title": "AI-админ для записи 24/7",
        "letter_title": "AI-админ для записи",
        "fits": frozenset({"beauty", "barbershop", "medical"}),
        "subject": "Запись клиентов круглосуточно — идея ASIMO",
        "idea": (
            "Поставить AI-администратора, который круглосуточно отвечает "
            "в мессенджерах и на сайте, предлагает свободное время и фиксирует запись. "
            "Утром сотрудник видит готовую заявку, а не пропущенное ночное обращение."
        ),
        "case": (
            "Как это устроено у нас: ассистент закрывает типовые вопросы вне смены "
            "и оставляет подтверждённую запись, а живой сотрудник подключается "
            "только если вопрос нестандартный."
        ),
    },
    "ai_agent": {
        "title": "AI-агент для заявок и продаж в Telegram, Instagram, WhatsApp и на сайте",
        "letter_title": "AI-агент заявок в мессенджерах и на сайте",
        "fits": frozenset(
            {
                "retail",
                "horeca",
                "construction",
                "car_sales",
                "car_rental",
                "medical",
                "beauty",
                "barbershop",
                "services",
                "education",
            }
        ),
        "subject": "Заявки из мессенджеров — идея ASIMO",
        "idea": (
            "Подключить AI-агента заявок в Telegram, Instagram, WhatsApp и на сайте: "
            "он уточняет запрос, собирает контакт и передаёт диалог человеку, "
            "когда клиент готов обсуждать покупку, бронь или запись."
        ),
        "case": (
            "Как это устроено у нас: агент ведёт первый диалог и собирает заявку, "
            "а менеджер получает уже понятный запрос, а не разрозненные сообщения "
            "из нескольких чатов."
        ),
    },
    "crm": {
        "title": "CRM и автоматизация учёта",
        "letter_title": "CRM и автоматизация учёта",
        "fits": frozenset({"car_sales", "car_rental", "construction"}),
        "subject": "Учёт заявок в CRM — идея ASIMO",
        "idea": (
            "Собрать заявки, статусы и повторные обращения в одной CRM, "
            "чтобы учёт продаж, аренды или объектов не оставался в таблицах "
            "и личных чатах. История клиента видна всей команде сразу."
        ),
        "case": (
            "Как это устроено у нас: карточка хранит источник заявки, статус "
            "и следующий шаг, поэтому сделка не зависит от одного менеджера "
            "и его личной переписки."
        ),
    },
    "docs": {
        "title": "Автоответы и обработка документов",
        "letter_title": "автоответы и обработка документов",
        "fits": frozenset(
            {"construction", "education", "services", "medical", "car_sales", "car_rental"}
        ),
        "subject": "Документы и автоответы — идея ASIMO",
        "idea": (
            "Настроить автоответы на частые вопросы и разбор входящих заявок: "
            "анкета или документ превращается в карточку с полями, "
            "а сотрудник проверяет только спорные случаи."
        ),
        "case": (
            "Как это устроено у нас: повторяющиеся вопросы закрывает автоответ, "
            "а из вложения остаётся аккуратная карточка, которую человек только подтверждает."
        ),
    },
    "marketer": {
        "title": "AI-маркетолог с автопостингом",
        "letter_title": "AI-маркетолог с автопостингом",
        "fits": frozenset(
            {"retail", "horeca", "beauty", "barbershop", "education", "services", "car_sales"}
        ),
        "subject": "Посты без ручной рутины — идея ASIMO",
        "idea": (
            "Подключить AI-маркетолога, который готовит посты по согласованному плану "
            "и публикует их после короткого подтверждения. "
            "Сборка каждой публикации уходит из ежедневной рутины."
        ),
        "case": (
            "Как это устроено у нас: темы и текст готовятся заранее, "
            "человек утверждает публикацию, а выход поста не держится на свободном часе сотрудника."
        ),
    },
    "sites": {
        "title": "Сайты и лендинги",
        "letter_title": "сайт или лендинг под заявки",
        "fits": frozenset(
            {
                "retail",
                "horeca",
                "construction",
                "car_sales",
                "car_rental",
                "medical",
                "beauty",
                "barbershop",
                "services",
                "education",
            }
        ),
        "subject": "Лендинг под заявки — идея ASIMO",
        "idea": (
            "Собрать короткий лендинг под одну услугу: понятный оффер, форма заявки "
            "и следующий шаг. Тогда интерес к услуге не упирается в устаревшую страницу."
        ),
        "case": (
            "Как это устроено у нас: одна страница отвечает на главный вопрос клиента "
            "и ведёт к заявке, без обещания переделать всю компанию за один шаг."
        ),
    },
}

# Если модель не выбрала подходящее, берём отраслевой запасной вариант.
DEFAULT_SOLUTIONS: dict[str, list[str]] = {
    "beauty": ["ai_admin", "ai_agent"],
    "barbershop": ["ai_admin", "ai_agent"],
    "medical": ["ai_admin", "docs"],
    "car_sales": ["crm", "ai_agent"],
    "car_rental": ["crm", "ai_agent"],
    "construction": ["crm", "docs"],
    "retail": ["ai_agent", "marketer"],
    "horeca": ["ai_agent", "marketer"],
    "education": ["ai_agent", "docs"],
    "services": ["ai_agent", "docs"],
}


def fits(industry: str, solution_id: str) -> bool:
    meta = SOLUTIONS.get(solution_id)
    if not meta:
        return False
    return industry in meta["fits"]  # type: ignore[operator]


def default_solutions(industry: str) -> list[str]:
    return list(DEFAULT_SOLUTIONS.get(industry, ["ai_agent"]))


def allowed_solutions(industry: str) -> list[str]:
    return [sid for sid, meta in SOLUTIONS.items() if industry in meta["fits"]]  # type: ignore[operator]
