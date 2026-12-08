"""Команды CLI asimo-outreach."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from asimo_outreach import __version__
from asimo_outreach.analyze import LLMError, analyze_companies

from asimo_outreach.collect import (
    collect_osm,
    import_companies,
    parse_city_token,
    read_company_csv,
    select_cities,
)
from asimo_outreach.config import load_settings
from asimo_outreach.db import Database, export_state, import_state
from asimo_outreach.find_emails import CONTACT_PATHS, find_company_emails
from asimo_outreach.generate import LetterError, load_letter_items, pending_companies, save_letters
from asimo_outreach.industries import DEFAULT_CITIES, INDUSTRIES
from asimo_outreach.net import PoliteFetcher
from asimo_outreach.review import export_review, import_review
from asimo_outreach.send import local_today, run_send
from asimo_outreach.sheet_queue import apply_confirmation, mark_in_review, rows_for_sheet

app = typer.Typer(
    no_args_is_help=True,
    help="ASIMO: компании Беларуси и России, общие email и отправка писем, которые написал агент.",
)


def _settings_db():
    settings = load_settings()
    return settings, Database(settings.db_path)


def _echo_errors(errors: list[str]) -> None:
    for item in errors[:20]:
        typer.echo(f"  {item}")
    if len(errors) > 20:
        typer.echo(f"  … ещё {len(errors) - 20}")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context, version: bool = typer.Option(False, "--version", help="Показать версию")) -> None:
    if version:
        typer.echo(__version__)
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()


@app.command()
def collect(
    csv: Path | None = typer.Option(None, "--csv", help="CSV: name,website,city,country,industry,source,description,oked,category"),
    osm: bool = typer.Option(False, "--osm", help="Собрать открытые точки OpenStreetMap"),
    cities: str | None = typer.Option(None, "--cities", help="Города через запятую. Пример: Минск,Москва или Брест:BY"),
    industries: str | None = typer.Option(None, "--industries", help="Ключи отраслей через запятую"),
    max_per_query: int = typer.Option(15, "--max-per-query", min=1, max=50),
    city_offset: int = typer.Option(0, "--city-offset", min=0, help="С какой позиции списка городов начать"),
    city_limit: int | None = typer.Option(None, "--city-limit", help="Сколько городов взять из списка"),
    rotate_daily: bool = typer.Option(
        False,
        "--rotate-daily",
        help="Каждый день брать следующее окно городов, чтобы обойти весь список",
    ),
) -> None:
    """Собрать компании. IT по названию, описанию, категории и ОКЭД не сохраняется."""
    if csv is None and not osm and not cities:
        typer.echo("Укажите источник: --csv файл или --osm.")
        typer.echo("Пример CSV: asimo-outreach collect --csv data/sample_companies.csv")
        typer.echo("Пример OSM: asimo-outreach collect --osm --rotate-daily --city-limit 6")
        raise typer.Exit(code=2)
    settings, db = _settings_db()
    try:
        if csv is not None:
            stats = import_companies(db, read_company_csv(str(csv)))
            _print_import(stats)
        if osm or cities:
            chosen = list(DEFAULT_CITIES)
            if cities:
                chosen = [parse_city_token(part) for part in cities.split(",") if part.strip()]
            chosen = select_cities(
                chosen,
                offset=city_offset,
                limit=city_limit,
                rotate_daily=rotate_daily,
                today=local_today(settings.timezone),
            )
            typer.echo("Города этого запуска: " + ", ".join(city for city, _country in chosen))
            selected = None
            if industries:
                selected = [part.strip() for part in industries.split(",") if part.strip()]
                unknown = [item for item in selected if item not in INDUSTRIES]
                if unknown:
                    typer.echo("Неизвестные отрасли: " + ", ".join(unknown))
                    typer.echo("Доступны: " + ", ".join(INDUSTRIES))
                    raise typer.Exit(code=2)
            stats = collect_osm(
                db,
                cities=chosen,
                industries=selected,
                max_per_query=max_per_query,
                overpass_url=settings.overpass_url,
                user_agent=settings.user_agent,
                delay_min=settings.delay_min,
                delay_max=settings.delay_max,
            )
            _print_import(stats)
            if stats.errors and stats.inserted == 0 and stats.updated == 0:
                raise typer.Exit(code=1)
    finally:
        db.close()


def _print_import(stats) -> None:
    typer.echo(
        "Компании: "
        f"новых {stats.inserted}, обновлено {stats.updated}, "
        f"отсеяно как IT {stats.skipped_it}, помечено IT {stats.excluded}, "
        f"пропущено {stats.skipped_invalid}."
    )
    if stats.errors:
        typer.echo("Ошибки источника:")
        _echo_errors(stats.errors)


@app.command("find-emails")
def find_emails(
    refresh: bool = typer.Option(False, "--refresh", help="Обойти сайты заново, даже если email уже есть"),
    limit: int | None = typer.Option(None, "--limit", help="Сколько сайтов обойти за этот запуск"),
) -> None:
    """Открыть главную, /contacts, /kontakty и /about. Взять только общие ящики."""
    settings, db = _settings_db()
    fetcher = PoliteFetcher(
        user_agent=settings.user_agent,
        delay_min=settings.delay_min,
        delay_max=settings.delay_max,
    )
    try:
        stats = find_company_emails(db, fetcher=fetcher, refresh=refresh, limit=limit)
    finally:
        fetcher.close()
        db.close()
    typer.echo(
        f"Сайтов: {stats.companies}. Страниц: {stats.pages}. "
        f"Закрыто robots.txt: {stats.blocked}. Новых email: {stats.emails}."
    )
    typer.echo(
        "Отброшено: "
        f"личные {stats.skipped_personal}, синтаксис {stats.skipped_syntax}, "
        f"без MX {stats.skipped_mx}, дубли {stats.duplicates}."
    )
    typer.echo("Страницы: " + ", ".join(CONTACT_PATHS))
    if stats.errors:
        _echo_errors(stats.errors)


@app.command()
def analyze() -> None:
    """Необязательный разбор через внешний API. Автоматизация его не вызывает."""
    settings, db = _settings_db()
    if not settings.llm_api_key:
        db.close()
        typer.echo("Задайте ASIMO_LLM_API_KEY в .env.")
        raise typer.Exit(code=2)
    try:
        stats = analyze_companies(db, settings)
    except LLMError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc
    finally:
        db.close()
    typer.echo(f"Разобрано: {stats.analyzed}. Пропущено без текста: {stats.skipped}.")
    if stats.errors:
        _echo_errors(stats.errors)


@app.command()
def pending(
    limit: int = typer.Option(30, "--limit", help="Сколько компаний отдать агенту за запуск"),
) -> None:
    """JSON компаний, которым агент ещё не написал письмо."""
    _settings, db = _settings_db()
    try:
        queue = pending_companies(db, limit=limit)
    finally:
        db.close()
    typer.echo(json.dumps(queue, ensure_ascii=False, indent=2))


@app.command("save-letter")
def save_letter_cmd(
    json_path: Path | None = typer.Option(None, "--json", help="Файл с письмом или списком писем"),
    force: bool = typer.Option(False, "--force", help="Заменить ещё не отправленное письмо"),
) -> None:
    """Принять письмо агента. Отправка ждёт подтверждения в Google Таблице."""
    if json_path is None:
        typer.echo("Передайте --json с письмами агента.")
        raise typer.Exit(code=2)
    _settings, db = _settings_db()
    try:
        try:
            items = load_letter_items(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, LetterError) as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=2) from exc
        stats = save_letters(db, items, force=force)
    finally:
        db.close()
    typer.echo(f"Писем сохранено: {stats.saved}. Они ждут выгрузки в таблицу.")
    if stats.errors:
        _echo_errors(stats.errors)
        raise typer.Exit(code=1)


@app.command("sheet-rows")
def sheet_rows() -> None:
    """JSON писем, которые ещё не выгружены в таблицу подтверждения."""
    _settings, db = _settings_db()
    try:
        rows = rows_for_sheet(db)
    finally:
        db.close()
    typer.echo(json.dumps(rows, ensure_ascii=False))


@app.command("mark-queued")
def mark_queued(
    ids: str = typer.Option(..., "--ids", help="draft_id через запятую, уже записанные в таблицу"),
) -> None:
    """Пометить письма как выгруженные в таблицу, чтобы не добавить их второй раз."""
    parsed: list[int] = []
    for part in ids.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            parsed.append(int(part))
        except ValueError:
            typer.echo(f"Не число: {part}")
            raise typer.Exit(code=2)
    _settings, db = _settings_db()
    try:
        updated = mark_in_review(db, parsed)
    finally:
        db.close()
    typer.echo(f"В таблице на подтверждении: {updated}.")


@app.command("apply-confirmation")
def apply_confirmation_cmd(
    json_path: Path = typer.Option(..., "--json", help="Список {draft_id, status} из таблицы"),
) -> None:
    """Принять из таблицы статусы «подтверждено» и «отклонено»."""
    _settings, db = _settings_db()
    try:
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=2) from exc
        if not isinstance(payload, list):
            typer.echo("JSON должен быть списком.")
            raise typer.Exit(code=2)
        approved, rejected = apply_confirmation(db, payload)
    finally:
        db.close()
    typer.echo(f"Подтверждено: {approved}. Отклонено: {rejected}.")


@app.command("state-export")
def state_export(path: Path = typer.Option(Path("data/state.json"), "--path")) -> None:
    """Сохранить базу в JSON, чтобы следующий запуск автоматизации её увидел."""
    _settings, db = _settings_db()
    try:
        payload = export_state(db)
    finally:
        db.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    typer.echo(f"Состояние записано в {path}.")


@app.command("state-import")
def state_import(path: Path = typer.Option(Path("data/state.json"), "--path")) -> None:
    """Загрузить JSON состояния. Если файла нет, база остаётся пустой."""
    if not path.exists():
        typer.echo(f"Файла {path} нет, начинаем с пустой базы.")
        return
    _settings, db = _settings_db()
    try:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            import_state(db, payload)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=2) from exc
    finally:
        db.close()
    typer.echo(f"Состояние загружено из {path}.")


@app.command("export-review")
def export_review_cmd(
    path: Path = typer.Option(Path("data/review.csv"), "--path", help="Куда выгрузить CSV"),
    force: bool = typer.Option(False, "--force", help="Перезаписать существующий CSV"),
    import_path: Path | None = typer.Option(None, "--import", help="Забрать из CSV статусы approved и rejected"),
) -> None:
    """Необязательная выгрузка писем в CSV. Для отправки она не нужна."""
    _settings, db = _settings_db()
    try:
        if import_path is not None:
            stats = import_review(db, import_path)
            typer.echo(f"Обновлено статусов: {stats.updated}. Без изменений: {stats.skipped}.")
            if stats.errors:
                _echo_errors(stats.errors)
                raise typer.Exit(code=1)
            return
        try:
            stats = export_review(db, path, force=force)
        except FileExistsError as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=2) from exc
        typer.echo(f"Писем в {path}: {stats.exported}.")
    finally:
        db.close()


@app.command()
def send(
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Потолок писем за день. Без флага берётся ASIMO_DAILY_LIMIT, по умолчанию 30.",
    ),
) -> None:
    """Отправить письма со статусом «подтверждено». Пауза 60–180 секунд, строка отписки, учёт bounce."""
    settings, db = _settings_db()
    cap = settings.daily_limit if limit is None else limit
    try:
        stats = run_send(db, settings, limit=cap)
    except (RuntimeError, ValueError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2) from exc
    finally:
        db.close()
    typer.echo(
        f"Отправлено: {stats.sent}. Ошибок: {stats.failed}. "
        f"Bounce: {stats.bounced}. Отписок: {stats.unsubscribed}. "
        f"Не взято в этот запуск: {stats.skipped}."
    )
    if stats.sent_ids:
        typer.echo("Отправленные draft_id: " + ",".join(str(item) for item in stats.sent_ids))
    if stats.errors:
        _echo_errors(stats.errors)


@app.command()
def stats() -> None:
    """Сводка по базе: компании, email, черновики, отказы."""
    settings, db = _settings_db()
    try:
        snapshot = db.stats()
        sent_today = db.count_sent_on(local_today(settings.timezone))
    finally:
        db.close()
    typer.echo(f"Компании в работе: {snapshot['companies']}. Отмечены как IT: {snapshot['excluded']}.")
    countries = snapshot["countries"] or {}
    typer.echo(
        "Страны: "
        + (", ".join(f"{code} {count}" for code, count in countries.items()) or "пока пусто")
    )
    industries = snapshot["industries"] or {}
    if industries:
        typer.echo("Отрасли: " + ", ".join(f"{key} {count}" for key, count in industries.items()))
    drafts = snapshot["drafts"] or {}
    typer.echo(f"Общие email: {snapshot['emails']}.")
    typer.echo(
        "Черновики: "
        + (", ".join(f"{status} {count}" for status, count in drafts.items()) or "нет")
    )
    typer.echo(f"Отправлено сегодня: {sent_today} из {settings.daily_limit}.")
    typer.echo(
        "Отказы: "
        f"{snapshot['suppressions']} "
        f"(отписка {snapshot['unsubscribed']}, bounce {snapshot['bounced']})."
    )
