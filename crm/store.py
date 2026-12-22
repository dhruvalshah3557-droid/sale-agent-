"""CRM queries. Approval-only. Never auto-send."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from crm.db import connect
from crm.drafts import build
from crm.qualify import email_status, priority_band, score_prospect

STATUSES = (
    "new", "qualified", "drafted", "pending", "approved", "rejected",
    "sent", "failed", "suppressed",
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None


def log(conn: sqlite3.Connection, kind: str, message: str) -> None:
    conn.execute(
        "INSERT INTO activity (kind, message, created_at) VALUES (?,?,?)",
        (kind, message, _now()),
    )


class Crm:
    def __init__(self, conn: sqlite3.Connection | None = None):
        self.conn = conn or connect()

    def stats(self) -> dict:
        c = self.conn
        def n(sql: str, params: tuple = ()) -> int:
            return c.execute(sql, params).fetchone()[0]

        by_country = [
            {"country": r["country"] or "(blank)", "n": r["n"]}
            for r in c.execute(
                "SELECT country, COUNT(*) AS n FROM prospects "
                "GROUP BY country ORDER BY n DESC LIMIT 20"
            )
        ]
        by_status = [
            {"status": r["status"], "n": r["n"]}
            for r in c.execute(
                "SELECT status, COUNT(*) AS n FROM prospects GROUP BY status"
            )
        ]
        by_band = [
            {"band": r["band"], "n": r["n"]}
            for r in c.execute(
                "SELECT priority_band AS band, COUNT(*) AS n FROM prospects "
                "WHERE priority_band != '' GROUP BY priority_band ORDER BY n DESC"
            )
        ]
        by_profession = [
            {"profession": r["profession"] or "(trade)", "n": r["n"]}
            for r in c.execute(
                "SELECT profession, COUNT(*) AS n FROM prospects "
                "GROUP BY profession ORDER BY n DESC LIMIT 20"
            )
        ]
        new_today = n(
            "SELECT COUNT(*) FROM prospects WHERE date(discovered_at) = date('now')"
        )
        new_week = n(
            "SELECT COUNT(*) FROM prospects "
            "WHERE discovered_at >= datetime('now', '-7 days')"
        )
        return {
            "prospects": n("SELECT COUNT(*) FROM prospects"),
            "new_today": new_today,
            "new_this_week": new_week,
            "with_email": n(
                "SELECT COUNT(*) FROM prospects WHERE email != '' AND email LIKE '%@%'"
            ),
            "verified_email": n(
                "SELECT COUNT(*) FROM prospects WHERE email_status = 'verified'"
            ),
            "unverified_email": n(
                "SELECT COUNT(*) FROM prospects "
                "WHERE email != '' AND email LIKE '%@%' AND email_status != 'verified'"
            ),
            "qualified": n("SELECT COUNT(*) FROM prospects WHERE qualified = 1"),
            "drafts_pending": n("SELECT COUNT(*) FROM drafts WHERE status = 'pending'"),
            "drafts_approved": n("SELECT COUNT(*) FROM drafts WHERE status = 'approved'"),
            "sent": n("SELECT COUNT(*) FROM send_log WHERE status = 'sent'"),
            "failed": n("SELECT COUNT(*) FROM send_log WHERE status = 'failed'"),
            "suppressed": n("SELECT COUNT(*) FROM suppressions"),
            "by_country": by_country,
            "by_status": by_status,
            "by_band": by_band,
            "by_profession": by_profession,
            "sending": "approval-only",
        }

    def list_prospects(
        self,
        q: str = "",
        country: str = "",
        category: str = "",
        status: str = "",
        min_score: int = 0,
        has_email: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        where = ["1=1"]
        params: list = []
        if q:
            where.append(
                "(company_name LIKE ? OR email LIKE ? OR city LIKE ? OR website LIKE ?)"
            )
            like = f"%{q}%"
            params.extend([like, like, like, like])
        if country:
            where.append("country LIKE ?")
            params.append(f"%{country}%")
        if category:
            where.append("category = ?")
            params.append(category)
        if status:
            where.append("status = ?")
            params.append(status)
        if min_score:
            where.append("score >= ?")
            params.append(min_score)
        if has_email == "yes":
            where.append("email != '' AND email LIKE '%@%'")
        elif has_email == "no":
            where.append("(email = '' OR email NOT LIKE '%@%')")
        clause = " AND ".join(where)
        total = self.conn.execute(
            f"SELECT COUNT(*) FROM prospects WHERE {clause}", params
        ).fetchone()[0]
        page = max(1, page)
        offset = (page - 1) * page_size
        rows = [
            dict(r)
            for r in self.conn.execute(
                f"SELECT * FROM prospects WHERE {clause} "
                f"ORDER BY score DESC, company_name LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            )
        ]
        return {"total": total, "page": page, "page_size": page_size, "rows": rows}

    def get_prospect(self, pid: int) -> dict | None:
        row = _row(self.conn.execute(
            "SELECT * FROM prospects WHERE id = ?", (pid,)
        ).fetchone())
        if not row:
            return None
        row["drafts"] = [
            dict(r) for r in self.conn.execute(
                "SELECT * FROM drafts WHERE prospect_id = ? ORDER BY wave", (pid,)
            )
        ]
        row["notes_list"] = [
            dict(r) for r in self.conn.execute(
                "SELECT * FROM notes WHERE prospect_id = ? ORDER BY id DESC", (pid,)
            )
        ]
        row["sends"] = [
            dict(r) for r in self.conn.execute(
                "SELECT * FROM send_log WHERE prospect_id = ? ORDER BY id DESC", (pid,)
            )
        ]
        return row

    def update_prospect(self, pid: int, fields: dict) -> dict | None:
        allowed = {
            "status", "notes", "follow_up", "person_name", "email", "phone",
            "website", "instagram", "linkedin", "category", "city", "country",
            "profession", "designation", "industry", "priority_band",
            "marketing_status",
        }
        sets = []
        params = []
        for k, v in fields.items():
            if k in allowed and v is not None:
                sets.append(f"{k} = ?")
                params.append(v)
        if "email" in fields:
            email = (fields.get("email") or "").strip().lower()
            sets.append("email_status = ?")
            params.append(email_status(email))
        if not sets:
            return self.get_prospect(pid)
        params.append(pid)
        self.conn.execute(
            f"UPDATE prospects SET {', '.join(sets)} WHERE id = ?", params
        )
        self.conn.commit()
        return self.get_prospect(pid)

    def add_note(self, pid: int, body: str) -> dict:
        self.conn.execute(
            "INSERT INTO notes (prospect_id, body, created_at) VALUES (?,?,?)",
            (pid, body.strip(), _now()),
        )
        log(self.conn, "note", f"Note on prospect {pid}")
        self.conn.commit()
        return {"ok": True}

    def create_draft(self, pid: int, wave: int = 1) -> dict:
        prospect = self.get_prospect(pid)
        if not prospect:
            return {"error": "not found"}
        built = build(prospect)
        existing = self.conn.execute(
            "SELECT id, status FROM drafts WHERE prospect_id = ? AND wave = ?",
            (pid, wave),
        ).fetchone()
        if existing and existing["status"] in {"approved", "sent"}:
            return {"error": f"draft already {existing['status']}", "id": existing["id"]}
        if existing:
            self.conn.execute(
                "UPDATE drafts SET subject=?, body_html=?, body_text=?, "
                "status='pending', compliance=?, created_at=? WHERE id=?",
                (
                    built["subject"], built["body_html"], built["body_text"],
                    built["compliance"], _now(), existing["id"],
                ),
            )
            draft_id = existing["id"]
        else:
            cur = self.conn.execute(
                "INSERT INTO drafts (prospect_id, wave, subject, body_html, "
                "body_text, status, compliance, created_at) "
                "VALUES (?,?,?,?,?,'pending',?,?)",
                (
                    pid, wave, built["subject"], built["body_html"],
                    built["body_text"], built["compliance"], _now(),
                ),
            )
            draft_id = cur.lastrowid
        self.conn.execute(
            "UPDATE prospects SET status = 'drafted' WHERE id = ? "
            "AND status IN ('new','qualified')",
            (pid,),
        )
        log(self.conn, "draft", f"Draft wave {wave} for {prospect['company_name']}")
        self.conn.commit()
        return {"id": draft_id, **built, "status": "pending"}

    def list_drafts(self, status: str = "", page: int = 1, page_size: int = 40) -> dict:
        where = "1=1"
        params: list = []
        if status:
            where = "d.status = ?"
            params.append(status)
        total = self.conn.execute(
            f"SELECT COUNT(*) FROM drafts d WHERE {where}", params
        ).fetchone()[0]
        offset = (max(1, page) - 1) * page_size
        rows = [
            dict(r)
            for r in self.conn.execute(
                f"""SELECT d.*, p.company_name, p.email, p.country, p.city,
                           p.score, p.category, p.email_status
                    FROM drafts d JOIN prospects p ON p.id = d.prospect_id
                    WHERE {where}
                    ORDER BY d.id DESC LIMIT ? OFFSET ?""",
                [*params, page_size, offset],
            )
        ]
        return {"total": total, "page": page, "rows": rows}

    def get_draft(self, did: int) -> dict | None:
        return _row(self.conn.execute(
            """SELECT d.*, p.company_name, p.email, p.country, p.city,
                      p.person_name, p.score, p.website, p.email_status
               FROM drafts d JOIN prospects p ON p.id = d.prospect_id
               WHERE d.id = ?""",
            (did,),
        ).fetchone())

    def edit_draft(self, did: int, subject: str | None, body_text: str | None,
                   body_html: str | None) -> dict | None:
        row = self.get_draft(did)
        if not row or row["status"] in {"sent"}:
            return None
        self.conn.execute(
            "UPDATE drafts SET subject=?, body_text=?, body_html=?, status='pending' "
            "WHERE id=?",
            (
                subject if subject is not None else row["subject"],
                body_text if body_text is not None else row["body_text"],
                body_html if body_html is not None else row["body_html"],
                did,
            ),
        )
        self.conn.commit()
        return self.get_draft(did)

    def approve_draft(self, did: int) -> dict:
        row = self.get_draft(did)
        if not row:
            return {"error": "not found"}
        if row["status"] == "sent":
            return {"error": "already sent"}
        if not (row.get("email") or "").strip():
            return {"error": "no published email"}
        self.conn.execute(
            "UPDATE drafts SET status='approved', reviewed_at=? WHERE id=?",
            (_now(), did),
        )
        self.conn.execute(
            "UPDATE prospects SET status='approved' WHERE id=?",
            (row["prospect_id"],),
        )
        log(self.conn, "approve", f"Approved draft {did} for {row['company_name']}")
        self.conn.commit()
        return {"ok": True, "id": did, "status": "approved"}

    def reject_draft(self, did: int) -> dict:
        row = self.get_draft(did)
        if not row:
            return {"error": "not found"}
        if row["status"] == "sent":
            return {"error": "already sent"}
        self.conn.execute(
            "UPDATE drafts SET status='rejected', reviewed_at=? WHERE id=?",
            (_now(), did),
        )
        self.conn.execute(
            "UPDATE prospects SET status='rejected' WHERE id=?",
            (row["prospect_id"],),
        )
        log(self.conn, "reject", f"Rejected draft {did} for {row['company_name']}")
        self.conn.commit()
        return {"ok": True, "id": did, "status": "rejected"}

    def approve_batch(self, ids: list[int]) -> dict:
        ok = 0
        errors = []
        for did in ids:
            result = self.approve_draft(did)
            if result.get("ok"):
                ok += 1
            else:
                errors.append({"id": did, "error": result.get("error")})
        return {"approved": ok, "errors": errors}

    def mark_sent(self, did: int, status: str, note: str = "") -> dict:
        row = self.get_draft(did)
        if not row:
            return {"error": "not found"}
        self.conn.execute(
            "INSERT INTO send_log (prospect_id, draft_id, email, company_name, "
            "status, note, sent_at) VALUES (?,?,?,?,?,?,?)",
            (
                row["prospect_id"], did, row["email"], row["company_name"],
                status, note, _now(),
            ),
        )
        if status == "sent":
            self.conn.execute(
                "UPDATE drafts SET status='sent', reviewed_at=? WHERE id=?",
                (_now(), did),
            )
            self.conn.execute(
                "UPDATE prospects SET status='sent', marketing_status='sent', "
                "last_contact_at=? WHERE id=?",
                (_now(), row["prospect_id"]),
            )
        else:
            self.conn.execute(
                "UPDATE prospects SET status='failed' WHERE id=?",
                (row["prospect_id"],),
            )
        log(self.conn, status, f"{status} {row['email']} ({row['company_name']})")
        self.conn.commit()
        return {"ok": True, "status": status}

    def send_log(self, page: int = 1, page_size: int = 50) -> dict:
        total = self.conn.execute("SELECT COUNT(*) FROM send_log").fetchone()[0]
        offset = (max(1, page) - 1) * page_size
        rows = [
            dict(r) for r in self.conn.execute(
                "SELECT * FROM send_log ORDER BY id DESC LIMIT ? OFFSET ?",
                (page_size, offset),
            )
        ]
        return {"total": total, "rows": rows}

    def activity(self, limit: int = 40) -> list[dict]:
        return [
            dict(r) for r in self.conn.execute(
                "SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)
            )
        ]

    def suppress(self, email: str, reason: str = "unsubscribe") -> dict:
        e = email.strip().lower()
        self.conn.execute(
            "INSERT OR IGNORE INTO suppressions (email, reason, created_at) "
            "VALUES (?,?,?)",
            (e, reason, _now()),
        )
        self.conn.execute(
            "UPDATE prospects SET status='suppressed' WHERE lower(email)=?", (e,)
        )
        log(self.conn, "suppress", f"{e}: {reason}")
        self.conn.commit()
        return {"ok": True}

    def is_suppressed(self, email: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM suppressions WHERE email = ?",
            ((email or "").strip().lower(),),
        ).fetchone()
        return bool(row)

    def rescore(self, pid: int) -> dict | None:
        row = self.get_prospect(pid)
        if not row:
            return None
        score, reason, category = score_prospect(row)
        self.conn.execute(
            "UPDATE prospects SET score=?, score_reason=?, category=?, "
            "priority_band=?, qualified=? WHERE id=?",
            (score, reason, category, priority_band(score),
             1 if score >= 55 else 0, pid),
        )
        self.conn.commit()
        return self.get_prospect(pid)
