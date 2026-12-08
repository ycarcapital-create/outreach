"""SQLite-хранилище компаний, писем и отказов."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    dedupe_key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    website TEXT,
    city TEXT,
    country TEXT NOT NULL,
    industry TEXT NOT NULL,
    source TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    oked TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    excluded_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    text TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    UNIQUE(company_id, url)
);

CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE,
    source_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analyses (
    company_id INTEGER PRIMARY KEY REFERENCES companies(id) ON DELETE CASCADE,
    summary TEXT NOT NULL,
    solution_ids TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    solution_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    sent_at TEXT,
    message_id TEXT,
    send_error TEXT
);

CREATE TABLE IF NOT EXISTS send_log (
    id INTEGER PRIMARY KEY,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    email TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    sent_on TEXT NOT NULL,
    status TEXT NOT NULL,
    smtp_code INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS suppressions (
    email TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_companies_industry ON companies(industry);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);
CREATE INDEX IF NOT EXISTS idx_send_log_day ON send_log(sent_on, status);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def commit(self) -> None:
        self.conn.commit()

    def get_company_by_key(self, key: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM companies WHERE dedupe_key = ?", (key,)
        ).fetchone()

    def insert_company(self, row: dict) -> int:
        now = utc_now()
        cur = self.conn.execute(
            """
            INSERT INTO companies (
                dedupe_key, name, website, city, country, industry, source,
                description, oked, category, excluded_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                row["dedupe_key"],
                row["name"],
                row.get("website"),
                row.get("city"),
                row["country"],
                row["industry"],
                row["source"],
                row.get("description") or "",
                row.get("oked") or "",
                row.get("category") or "",
                now,
                now,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_company(self, company_id: int, row: dict, *, excluded_reason: str | None) -> None:
        current = self.conn.execute(
            "SELECT * FROM companies WHERE id = ?", (company_id,)
        ).fetchone()
        if current is None:
            return
        self.conn.execute(
            """
            UPDATE companies SET
                dedupe_key = ?,
                name = ?,
                website = ?,
                city = ?,
                country = ?,
                industry = ?,
                source = ?,
                description = ?,
                oked = ?,
                category = ?,
                excluded_reason = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                row["dedupe_key"],
                row["name"] or current["name"],
                row.get("website") or current["website"],
                row.get("city") or current["city"],
                row["country"],
                row["industry"],
                row.get("source") or current["source"],
                row.get("description") or current["description"],
                row.get("oked") or current["oked"],
                row.get("category") or current["category"],
                excluded_reason,
                utc_now(),
                company_id,
            ),
        )
        self.conn.commit()

    def exclude_company(self, company_id: int, reason: str) -> None:
        self.conn.execute(
            "UPDATE companies SET excluded_reason = ?, updated_at = ? WHERE id = ?",
            (reason, utc_now(), company_id),
        )
        self.conn.commit()

    def count_active_companies(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM companies WHERE excluded_reason IS NULL"
        ).fetchone()
        return int(row["n"])

    def companies_for_fetch(self, *, refresh: bool) -> list[sqlite3.Row]:
        if refresh:
            return list(
                self.conn.execute(
                    """
                    SELECT * FROM companies
                    WHERE excluded_reason IS NULL AND website IS NOT NULL AND website != ''
                    ORDER BY id
                    """
                )
            )
        return list(
            self.conn.execute(
                """
                SELECT * FROM companies
                WHERE excluded_reason IS NULL AND website IS NOT NULL AND website != ''
                  AND (
                    id NOT IN (SELECT company_id FROM emails)
                    OR id NOT IN (SELECT company_id FROM pages)
                  )
                ORDER BY
                  CASE WHEN id IN (SELECT company_id FROM emails)
                        AND id NOT IN (SELECT company_id FROM pages) THEN 0 ELSE 1 END,
                  id
                """
            )
        )

    def save_page(self, company_id: int, url: str, text: str) -> None:
        self.conn.execute(
            """
            INSERT INTO pages (company_id, url, text, fetched_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(company_id, url) DO UPDATE SET text = excluded.text, fetched_at = excluded.fetched_at
            """,
            (company_id, url, text, utc_now()),
        )
        self.conn.commit()

    def add_email(self, company_id: int, email: str, source_url: str) -> bool:
        try:
            self.conn.execute(
                """
                INSERT INTO emails (company_id, email, source_url, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (company_id, email, source_url, utc_now()),
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def emails_for_company(self, company_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT email FROM emails WHERE company_id = ? ORDER BY email",
            (company_id,),
        )
        return [row["email"] for row in rows]

    def companies_for_analysis(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT * FROM companies
                WHERE excluded_reason IS NULL
                ORDER BY id
                """
            )
        )

    def page_text(self, company_id: int) -> str:
        rows = self.conn.execute(
            "SELECT text FROM pages WHERE company_id = ? ORDER BY url",
            (company_id,),
        )
        return "\n".join(row["text"] for row in rows if row["text"])

    def save_analysis(self, company_id: int, summary: str, solution_ids_json: str, model: str) -> None:
        self.conn.execute(
            """
            INSERT INTO analyses (company_id, summary, solution_ids, model, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(company_id) DO UPDATE SET
                summary = excluded.summary,
                solution_ids = excluded.solution_ids,
                model = excluded.model,
                created_at = excluded.created_at
            """,
            (company_id, summary, solution_ids_json, model, utc_now()),
        )
        self.conn.commit()

    def companies_for_letters(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT c.*, a.summary, a.solution_ids
                FROM companies c
                JOIN analyses a ON a.company_id = c.id
                WHERE c.excluded_reason IS NULL
                ORDER BY c.id
                """
            )
        )

    def drafts_for_email(self, email: str) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM drafts WHERE lower(email) = lower(?) ORDER BY id",
                (email,),
            )
        )

    def add_draft(self, row: dict) -> int:
        now = utc_now()
        cur = self.conn.execute(
            """
            INSERT INTO drafts (
                company_id, email, subject, body, status, word_count, solution_ids,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["company_id"],
                row["email"],
                row["subject"],
                row["body"],
                row.get("status") or "draft",
                row["word_count"],
                row["solution_ids"],
                now,
                now,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def drafts_for_export(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT d.*, c.name AS company, c.city, c.country, c.industry, a.summary
                FROM drafts d
                JOIN companies c ON c.id = d.company_id
                LEFT JOIN analyses a ON a.company_id = c.id
                ORDER BY d.id
                """
            )
        )

    def get_draft(self, draft_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()

    def update_draft_review(self, draft_id: int, *, status: str, subject: str, body: str, word_count: int) -> None:
        self.conn.execute(
            """
            UPDATE drafts
            SET status = ?, subject = ?, body = ?, word_count = ?, updated_at = ?, send_error = NULL
            WHERE id = ?
            """,
            (status, subject, body, word_count, utc_now(), draft_id),
        )
        self.conn.commit()

    def approved_drafts(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT d.*, c.excluded_reason
                FROM drafts d
                JOIN companies c ON c.id = d.company_id
                WHERE d.status = 'approved' AND c.excluded_reason IS NULL
                ORDER BY d.id
                """
            )
        )

    def count_sent_on(self, day: date) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM send_log WHERE status = 'sent' AND sent_on = ?",
            (day.isoformat(),),
        ).fetchone()
        return int(row["n"])

    def sent_emails(self) -> set[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT lower(email) AS email FROM send_log WHERE status IN ('sent', 'bounced')"
        )
        return {row["email"] for row in rows}

    def suppressed_emails(self) -> set[str]:
        rows = self.conn.execute("SELECT lower(email) AS email FROM suppressions")
        return {row["email"] for row in rows}

    def suppress(self, email: str, reason: str, detail: str = "") -> None:
        self.conn.execute(
            """
            INSERT INTO suppressions (email, reason, detail, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                reason = CASE
                    WHEN suppressions.reason = 'unsubscribe' THEN suppressions.reason
                    ELSE excluded.reason
                END,
                detail = CASE
                    WHEN suppressions.reason = 'unsubscribe' THEN suppressions.detail
                    ELSE excluded.detail
                END
            """,
            (email.lower(), reason, detail, utc_now()),
        )
        if reason == "unsubscribe":
            self.conn.execute(
                """
                UPDATE drafts SET status = 'rejected', updated_at = ?, send_error = ?
                WHERE email = ? AND status = 'approved'
                """,
                (utc_now(), "отписка", email.lower()),
            )
        elif reason == "bounce":
            self.conn.execute(
                """
                UPDATE drafts SET status = 'bounced', updated_at = ?, send_error = ?
                WHERE email = ? AND status IN ('approved', 'sent')
                """,
                (utc_now(), detail or "bounce", email.lower()),
            )
        self.conn.commit()

    def mark_sent(self, draft_id: int, email: str, day: date, message_id: str) -> None:
        now = utc_now()
        self.conn.execute(
            """
            UPDATE drafts
            SET status = 'sent', sent_at = ?, message_id = ?, send_error = NULL, updated_at = ?
            WHERE id = ?
            """,
            (now, message_id, now, draft_id),
        )
        self.conn.execute(
            """
            INSERT INTO send_log (draft_id, email, sent_at, sent_on, status, detail)
            VALUES (?, ?, ?, ?, 'sent', '')
            """,
            (draft_id, email, now, day.isoformat()),
        )
        self.conn.commit()

    def mark_send_failure(self, draft_id: int, email: str, day: date, *, bounced: bool, code: int | None, detail: str) -> None:
        now = utc_now()
        status = "bounced" if bounced else "approved"
        self.conn.execute(
            """
            UPDATE drafts
            SET status = ?, send_error = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, detail[:500], now, draft_id),
        )
        self.conn.execute(
            """
            INSERT INTO send_log (draft_id, email, sent_at, sent_on, status, smtp_code, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_id,
                email,
                now,
                day.isoformat(),
                "bounced" if bounced else "failed",
                code,
                detail[:500],
            ),
        )
        self.conn.commit()

    def stats(self) -> dict[str, object]:
        def count(sql: str, params: tuple = ()) -> int:
            return int(self.conn.execute(sql, params).fetchone()["n"])

        industries = list(
            self.conn.execute(
                """
                SELECT industry, COUNT(*) AS n FROM companies
                WHERE excluded_reason IS NULL
                GROUP BY industry ORDER BY industry
                """
            )
        )
        countries = list(
            self.conn.execute(
                """
                SELECT country, COUNT(*) AS n FROM companies
                WHERE excluded_reason IS NULL
                GROUP BY country ORDER BY country
                """
            )
        )
        draft_status = list(
            self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM drafts GROUP BY status ORDER BY status"
            )
        )
        return {
            "companies": count("SELECT COUNT(*) AS n FROM companies WHERE excluded_reason IS NULL"),
            "excluded": count("SELECT COUNT(*) AS n FROM companies WHERE excluded_reason IS NOT NULL"),
            "countries": {row["country"]: row["n"] for row in countries},
            "industries": {row["industry"]: row["n"] for row in industries},
            "emails": count("SELECT COUNT(*) AS n FROM emails"),
            "drafts": {row["status"]: row["n"] for row in draft_status},
            "suppressions": count("SELECT COUNT(*) AS n FROM suppressions"),
            "unsubscribed": count("SELECT COUNT(*) AS n FROM suppressions WHERE reason = 'unsubscribe'"),
            "bounced": count("SELECT COUNT(*) AS n FROM suppressions WHERE reason = 'bounce'"),
        }


STATE_TABLES = (
    "companies",
    "pages",
    "emails",
    "analyses",
    "drafts",
    "send_log",
    "suppressions",
)


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return [row["name"] for row in rows]


def export_state(db: "Database") -> dict:
    payload: dict[str, object] = {"version": 1}
    for table in STATE_TABLES:
        columns = _table_columns(db.conn, table)
        rows = db.conn.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
        payload[table] = [{column: row[column] for column in columns} for row in rows]
    return payload


def import_state(db: "Database", payload: dict) -> None:
    if payload.get("version") != 1:
        raise ValueError("неизвестная версия файла состояния")
    db.conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for table in reversed(STATE_TABLES):
            db.conn.execute(f"DELETE FROM {table}")
        for table in STATE_TABLES:
            columns = _table_columns(db.conn, table)
            for row in payload.get(table) or []:
                if not isinstance(row, dict):
                    continue
                present = [column for column in columns if column in row]
                if not present:
                    continue
                placeholders = ", ".join("?" for _ in present)
                db.conn.execute(
                    f"INSERT INTO {table} ({', '.join(present)}) VALUES ({placeholders})",
                    [row[column] for column in present],
                )
        db.conn.commit()
    finally:
        db.conn.execute("PRAGMA foreign_keys = ON")
