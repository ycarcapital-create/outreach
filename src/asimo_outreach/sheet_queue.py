"""Очередь писем для таблицы подтверждения."""

from __future__ import annotations

from asimo_outreach.db import Database

CONFIRM_OK = {"подтверждено", "подтвержден", "approved"}
CONFIRM_NO = {"отклонено", "rejected"}


def rows_for_sheet(db: Database) -> list[dict]:
    rows = []
    for row in db.drafts_for_export():
        if row["status"] != "draft":
            continue
        rows.append(
            {
                "draft_id": int(row["id"]),
                "status": "на подтверждении",
                "company": row["company"],
                "email": row["email"],
                "city": row["city"] or "",
                "country": row["country"],
                "industry": row["industry"],
                "subject": row["subject"],
                "body": row["body"],
            }
        )
    return rows


def mark_in_review(db: Database, draft_ids: list[int]) -> int:
    updated = 0
    for draft_id in draft_ids:
        draft = db.get_draft(draft_id)
        if draft is None or draft["status"] != "draft":
            continue
        db.update_draft_review(
            draft_id,
            status="in_review",
            subject=draft["subject"],
            body=draft["body"],
            word_count=int(draft["word_count"]),
        )
        updated += 1
    return updated


def apply_confirmation(db: Database, items: list[dict]) -> tuple[int, int]:
    approved = 0
    rejected = 0
    for item in items:
        try:
            draft_id = int(item["draft_id"])
        except (KeyError, TypeError, ValueError):
            continue
        decision = str(item.get("status") or "").strip().lower()
        if decision in CONFIRM_OK:
            status = "approved"
        elif decision in CONFIRM_NO:
            status = "rejected"
        else:
            continue
        draft = db.get_draft(draft_id)
        if draft is None or draft["status"] in {"sent", "bounced"}:
            continue
        if draft["status"] == status:
            continue
        db.update_draft_review(
            draft_id,
            status=status,
            subject=draft["subject"],
            body=draft["body"],
            word_count=int(draft["word_count"]),
        )
        if status == "approved":
            approved += 1
        else:
            rejected += 1
    return approved, rejected
