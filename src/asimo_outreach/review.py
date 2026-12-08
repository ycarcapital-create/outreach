"""CSV для ручной пометки approved / rejected."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from asimo_outreach.db import Database
from asimo_outreach.generate import count_words, validate_letter
from asimo_outreach.generate import LetterError

COLUMNS = (
    "draft_id",
    "status",
    "company",
    "email",
    "city",
    "country",
    "industry",
    "subject",
    "body",
    "summary",
    "solutions",
)


@dataclass
class ReviewStats:
    exported: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def export_review(db: Database, path: Path, *, force: bool = False) -> ReviewStats:
    if path.exists() and not force:
        raise FileExistsError(f"{path} уже есть. Повторите с --force, чтобы перезаписать.")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = db.drafts_for_export()
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "draft_id": row["id"],
                    "status": row["status"],
                    "company": row["company"],
                    "email": row["email"],
                    "city": row["city"] or "",
                    "country": row["country"],
                    "industry": row["industry"],
                    "subject": row["subject"],
                    "body": row["body"],
                    "summary": row["summary"] or "",
                    "solutions": row["solution_ids"],
                }
            )
    return ReviewStats(exported=len(rows))


def import_review(db: Database, path: Path) -> ReviewStats:
    stats = ReviewStats()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for line_no, row in enumerate(reader, start=2):
            raw_status = (row.get("status") or "").strip().lower()
            if raw_status not in {"approved", "rejected"}:
                stats.skipped += 1
                continue
            try:
                draft_id = int(row.get("draft_id") or "")
            except ValueError:
                stats.errors.append(f"строка {line_no}: нет draft_id")
                continue
            draft = db.get_draft(draft_id)
            if draft is None:
                stats.errors.append(f"строка {line_no}: черновик {draft_id} не найден")
                continue
            if draft["status"] in {"sent", "bounced"}:
                stats.errors.append(f"строка {line_no}: письмо {draft_id} уже уходило, статус не меняем")
                continue
            subject = (row.get("subject") or draft["subject"]).strip()
            body = row.get("body") or draft["body"]
            company = db.conn.execute(
                "SELECT name, city, description FROM companies WHERE id = ?",
                (draft["company_id"],),
            ).fetchone()
            allowed = ""
            if company is not None:
                allowed = "\n".join(
                    [
                        company["name"] or "",
                        company["city"] or "",
                        company["description"] or "",
                        db.page_text(int(draft["company_id"])),
                    ]
                )
            try:
                validate_letter(subject, body, allowed_text=allowed)
            except LetterError as exc:
                stats.errors.append(f"строка {line_no}: {exc}")
                continue
            db.update_draft_review(
                draft_id,
                status=raw_status,
                subject=subject,
                body=body,
                word_count=count_words(body),
            )
            stats.updated += 1
    return stats
