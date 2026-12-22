"""Import prospects_sheet.csv into the Colour Diam CRM. Dedupes by name/email."""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

from crm.db import PROJECT_ROOT, connect
from crm.qualify import email_status, priority_band, score_prospect

try:  # optional but installed: reject malformed addresses at import
    from email_validator import validate_email, EmailNotValidError
except Exception:  # pragma: no cover - graceful when the lib is absent
    validate_email = None
    EmailNotValidError = Exception

CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
STATE_PATH = PROJECT_ROOT / "data" / "send_state.csv"


def name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _sent_emails(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            email = (row.get("email") or "").strip().lower()
            status = (row.get("status") or "").strip()
            if email and status:
                out[email] = status
    return out


def load(path: Path | None = None, limit: int = 0) -> dict:
    csv_path = path or CSV_PATH
    conn = connect()
    inserted = 0
    skipped = 0
    sent_map = _sent_emails(STATE_PATH)
    with csv_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        company = (r.get("company name") or "").strip()
        if not company:
            skipped += 1
            continue
        email = (r.get("email address") or "").strip().lower()
        if email and validate_email is not None:
            try:
                email = validate_email(email, check_deliverability=False).normalized.lower()
            except EmailNotValidError:
                skipped += 1
                continue
        nk = name_key(company)
        ek = email or nk
        score, reason, category = score_prospect({
            "company_name": company,
            "country": r.get("country") or "",
            "city": r.get("city") or "",
            "website": r.get("website") or "",
            "email": email,
            "phone": r.get("contact number") or "",
            "instagram": r.get("instagram") or "",
            "profession": r.get("profession") or "",
            "designation": r.get("designation") or "",
        })
        prior = sent_map.get(email, "")
        status = "new"
        marketing_status = "not_contacted"
        if prior == "sent":
            status = "sent"
            marketing_status = "sent"
        elif prior == "failed":
            status = "failed"
        cur = conn.execute(
            """INSERT OR IGNORE INTO prospects
               (company_name, country, city, address, website, email, phone,
                instagram, linkedin, person_name, category, profession,
                designation, industry, priority_band, marketing_status,
                source, source_url, email_status, score, score_reason,
                qualified, status, name_key, email_key)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                company,
                (r.get("country") or "").strip(),
                (r.get("city") or "").strip(),
                (r.get("address") or "").strip(),
                (r.get("website") or "").strip(),
                email,
                (r.get("contact number") or "").strip(),
                (r.get("instagram") or "").strip(),
                (r.get("linkedin") or "").strip(),
                (r.get("person name") or "").strip(),
                category,
                (r.get("profession") or "").strip(),
                (r.get("designation") or "").strip(),
                (r.get("industry") or "").strip(),
                priority_band(score),
                marketing_status,
                (r.get("source") or "").strip() or "prospects_sheet.csv",
                (r.get("source url") or "").strip()
                or (r.get("website") or "").strip(),
                email_status(email),
                score,
                reason,
                1 if score >= 55 else 0,
                status,
                nk,
                ek,
            ),
        )
        if cur.rowcount:
            inserted += 1
        else:
            skipped += 1
        if limit and inserted >= limit:
            break
    if sent_map:
        for email, st in sent_map.items():
            if st in {"sent", "failed"}:
                conn.execute(
                    "UPDATE prospects SET status = ? WHERE lower(email) = ? "
                    "AND status IN ('new','qualified','drafted')",
                    (st, email),
                )
    conn.execute(
        "INSERT INTO activity (kind, message) VALUES (?,?)",
        ("import", f"Imported {inserted} prospects from {csv_path.name}"),
    )
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM prospects").fetchone()[0]
    conn.close()
    return {"inserted": inserted, "skipped": skipped, "total": total}


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    print(load(limit=lim))
