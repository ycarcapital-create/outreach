"""Команды CLI asimo-outreach."""

from __future__ import annotations

from pathlib import Path

import typer

from asimo_outreach import __version__
from asimo_outreach.analyze import LLMError, analyze_companies
from asimo_outreach.collect import (
    collect_osm,
    import_companies,
    parse_city_token,
    read_company_csv,
)
from asimo_outreach.config import load_settings
from asimo_outreach.db import Database
from asimo_outreach.find_emails import CONTACT_PATHS, find_company_emails
from asimo_outreach.generate import generate_letters
from asimo_outreach.industries import INDUSTRIES
from asimo_outreach.net import PoliteFetcher
from asimo_outreach.review import export_review, import_review
from asimo_outreach.send import local_today, run_send

app = typer.Typer(
    no_args_is_help=True,
    help="ASIMO: компании Беларуси и России, общие email, черновики и отправка после проверки.",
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
) -> None:
    """Собрать компании. IT по названию, описанию, категории и ОКЭД не сохраняется."""
    if csv is None and not osm and not cities:
        typer.echo("Укажите источник: --csv файл или --osm.")
        typer.echo("Пример CSV: asimo-outreach collect --csv data/sample_companies.csv")
        typer.echo("Пример OSM: asimo-outreach collect --osm --cities Минск,Москва")
        raise typer.Exit(code=2)
    settings, db = _settings_db()
    try:
        if csv is not None:
            stats = import_companies(db, read_company_csv(str(csv)))
            _print_import(stats)
        if osm or cities:
            chosen = None
            if cities:
                chosen = [parse_city_token(part) for part in cities.split(",") if part.strip()]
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
) -> None:
    """Открыть главную, /contacts, /kontakty и /about. Взять только общие ящики."""
    settings, db = _settings_db()
    fetcher = PoliteFetcher(
        user_agent=settings.user_agent,
        delay_min=settings.delay_min,
        delay_max=settings.delay_max,
    )
    try:
        stats = find_company_emails(db, fetcher=fetcher, refresh=refresh)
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
    """Прочитать текст сайта моделью и выбрать 1–2 решения ASIMO."""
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
def generate(
    force: bool = typer.Option(False, "--force", help="Собрать новый черновик, если старый ещё не отправлен"),
) -> None:
    """Собрать письмо на русском: 90–140 слов, одна идея, один кейс, без цены."""
    _settings, db = _settings_db()
    try:
        stats = generate_letters(db, force=force)
    finally:
        db.close()
    typer.echo(f"Черновиков: {stats.drafts}. Пропущено: {stats.skipped}.")
    if stats.errors:
        _echo_errors(stats.errors)


@app.command("export-review")
def export_review_cmd(
    path: Path = typer.Option(Path("data/review.csv"), "--path", help="Куда выгрузить CSV"),
    force: bool = typer.Option(False, "--force", help="Перезаписать существующий CSV"),
    import_path: Path | None = typer.Option(None, "--import", help="Забрать из CSV статусы approved и rejected"),
) -> None:
    """Выгрузить черновики. Статус approved или rejected ставится в CSV вручную."""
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
        typer.echo(f"Черновиков в {path}: {stats.exported}.")
        typer.echo("В колонке status поставьте approved или rejected и верните файл:")
        typer.echo(f"asimo-outreach export-review --import {path}")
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
    """Отправить только approved. Пауза 60–180 секунд, строка отписки, учёт bounce."""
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
