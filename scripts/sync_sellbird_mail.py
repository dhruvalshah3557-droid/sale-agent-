"""Import campaign sends and marketing@ mail into Sellbird.

The HTML campaign writes data/send_state.csv, not sellbird.db. This fills
the Outbox (sent) and Replies (inbox) so the dashboard has a record.

    .venv/bin/python scripts/sync_sellbird_mail.py
"""

from __future__ import annotations

import csv
import email
import email.policy
import imaplib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from email.utils import parseaddr
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "sellbird.db"
STATE_CSV = PROJECT_ROOT / "data" / "send_state.csv"
PROSPECTS_CSV = PROJECT_ROOT / "data" / "prospects_sheet.csv"
TEMPLATE_TXT = PROJECT_ROOT / "templates" / "newsletter_intro.txt"
SUBJECT = "Natural Fancy Colour Diamonds and Fine Jewellery"
CAMPAIGN_NAME = "Newsletter intro (HTML campaign)"


def load_dotenv() -> dict[str, str]:
    env: dict[str, str] = {}
    path = PROJECT_ROOT / ".env"
    if path.is_file():
        for ln in path.read_text(encoding="utf-8").splitlines():
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            env[k.strip()] = v
            os.environ.setdefault(k.strip(), v)
    return env


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


def template_text() -> str:
    raw = TEMPLATE_TXT.read_text(encoding="utf-8")
    lines = raw.splitlines()
    if lines and lines[0].lower().startswith("subject:"):
        lines = lines[1:]
    return "\n".join(lines).lstrip("\n")


def greet(body: str, first_name: str, company: str) -> str:
    if first_name:
        return body.replace("Dear {{first_name}},", f"Dear {first_name},")
    if company:
        return body.replace("Dear {{first_name}},", f"Dear {company} team,")
    return body.replace("Dear {{first_name}},", "Hello,")


def sheet_index() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not PROSPECTS_CSV.is_file():
        return out
    with PROSPECTS_CSV.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            email_addr = (row.get("email address") or "").strip().lower()
            if email_addr:
                out[email_addr] = row
    return out


GENERIC_LOCALS = {
    "info", "sales", "contact", "hello", "hi", "support", "admin", "office",
    "enquiries", "enquiry", "care", "customerservice", "customerservices",
    "service", "mail", "email", "orders", "billing", "accounts", "account",
    "team", "help", "noreply", "no-reply",
}


def first_name_for(row: dict, email_addr: str) -> str:
    name = (row.get("person name") or "").strip()
    if name:
        return name.split()[0]
    if "@" not in email_addr:
        return ""
    local = email_addr.split("@")[0]
    token = local.replace(".", " ").replace("_", " ").replace("-", " ").split()[0]
    if token in GENERIC_LOCALS or not token.isalpha() or len(token) < 2:
        return ""
    company = (row.get("company name") or "").lower()
    domain = email_addr.split("@")[-1].split(".")[0]
    if token in company or token == domain:
        return ""
    return token.capitalize()


def import_sends(con: sqlite3.Connection) -> dict[str, int]:
    sheet = sheet_index()
    body_tpl = template_text()
    cur = con.cursor()
    existing = {r[0] for r in cur.execute(
        "SELECT lower(to_email) FROM outbox WHERE status='sent' AND to_email != ''")}
    campaign_id = ""
    row = cur.execute("SELECT id FROM campaigns WHERE name = ?", (CAMPAIGN_NAME,)).fetchone()
    if row:
        campaign_id = row[0]
    else:
        campaign_id = new_id()
        cur.execute(
            """INSERT INTO campaigns
               (id, name, channel, instantly_campaign_id, sequence_json,
                prospect_ids_json, status, created_at)
               VALUES (?, ?, 'email', '', '[]', '[]', 'active', ?)""",
            (campaign_id, CAMPAIGN_NAME, now_iso()),
        )

    added = skipped = prospects_added = 0
    if not STATE_CSV.is_file():
        con.commit()
        return {"added": 0, "skipped": 0, "prospects": 0}

    with STATE_CSV.open(encoding="utf-8", newline="") as f:
        for rec in csv.DictReader(f):
            if (rec.get("status") or "").strip() != "sent":
                continue
            to_email = (rec.get("email") or "").strip().lower()
            if not to_email or to_email in existing:
                skipped += 1
                continue
            company_name = (rec.get("company") or "").strip()
            sheet_row = sheet.get(to_email, {})
            if not company_name:
                company_name = (sheet_row.get("company name") or "").strip()
            first = first_name_for(sheet_row, to_email)
            body = greet(body_tpl, first, company_name)
            ts = (rec.get("timestamp") or now_iso()).replace("Z", "")
            if ts.endswith("+00:00"):
                ts = ts[:-6]
            sent_at = ts[:19] if len(ts) >= 19 else now_iso()

            prospect = cur.execute(
                "SELECT id FROM prospects WHERE email = ?", (to_email,)).fetchone()
            if prospect:
                prospect_id = prospect[0]
            else:
                prospect_id = new_id()
                domain = to_email.split("@")[-1] if "@" in to_email else ""
                company_id = ""
                if domain:
                    found = cur.execute(
                        "SELECT id FROM companies WHERE domain = ?", (domain,)).fetchone()
                    if found:
                        company_id = found[0]
                    else:
                        company_id = new_id()
                        cur.execute(
                            """INSERT INTO companies
                               (id, name, domain, website, industry, location, source,
                                created_at, updated_at)
                               VALUES (?, ?, ?, ?, 'Jewellery retail', ?, 'html_campaign', ?, ?)""",
                            (company_id, company_name, domain,
                             sheet_row.get("website") or "",
                             sheet_row.get("city") or sheet_row.get("country") or "",
                             sent_at, sent_at),
                        )
                cur.execute(
                    """INSERT INTO prospects
                       (id, company_id, first_name, last_name, email, email_status,
                        source, status, company, industry, created_at, updated_at)
                       VALUES (?, ?, ?, '', ?, 'guess', 'html_campaign', 'contacted',
                               ?, 'Jewellery retail', ?, ?)""",
                    (prospect_id, company_id, first, to_email, company_name,
                     sent_at, sent_at),
                )
                prospects_added += 1

            note = (rec.get("note") or "").lower()
            provider = "brevo" if "brevo" in note else "smtp"
            item_id = new_id()
            cur.execute(
                """INSERT INTO outbox
                   (id, campaign_id, prospect_id, step, kind, to_email, subject, body,
                    status, send_at, sent_at, provider, created_at, updated_at)
                   VALUES (?, ?, ?, 1, 'sequence', ?, ?, ?, 'sent', ?, ?, ?, ?, ?)""",
                (item_id, campaign_id, prospect_id, to_email, SUBJECT, body,
                 sent_at, sent_at, provider, sent_at, sent_at),
            )
            existing.add(to_email)
            added += 1
    con.commit()
    return {"added": added, "skipped": skipped, "prospects": prospects_added}


def _plain(msg) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is None:
            return ""
        text = part.get_content()
        if part.get_content_type() == "text/html":
            text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()[:4000]
    except Exception:
        return ""


def _bounced_address(text: str) -> str:
    m = re.search(r"[\w.+\-]+@[\w.\-]+\.[A-Za-z]{2,}", text)
    return (m.group(0).lower() if m else "")


def import_inbox(con: sqlite3.Connection, env: dict[str, str], limit: int = 200) -> dict[str, int]:
    host = env.get("IMAP_HOST", "").strip()
    user = env.get("IMAP_USERNAME", "").strip()
    password = env.get("IMAP_PASSWORD", "").strip()
    port = int(env.get("IMAP_PORT", "993") or 993)
    if not (host and user and password):
        return {"fetched": 0, "replies": 0, "bounces": 0, "error": 1}

    conn = imaplib.IMAP4_SSL(host, port, timeout=30)
    conn.login(user, password)
    conn.select("INBOX")
    status, data = conn.search(None, "ALL")
    if status != "OK" or not data or not data[0]:
        conn.logout()
        return {"fetched": 0, "replies": 0, "bounces": 0}

    ids = data[0].split()[-limit:]
    cur = con.cursor()
    replies = bounces = fetched = 0
    bounce_from = ("mailer-daemon", "postmaster", "mail-daemon")
    for msg_id in ids:
        status, parts = conn.fetch(msg_id, "(RFC822)")
        if status != "OK" or not parts or not isinstance(parts[0], tuple):
            continue
        parsed = email.message_from_bytes(parts[0][1], policy=email.policy.default)
        fetched += 1
        from_email = parseaddr(str(parsed.get("From", "")))[1].lower()
        subject = str(parsed.get("Subject", ""))
        body = _plain(parsed)
        message_id = str(parsed.get("Message-ID", "")).strip()
        dedup = message_id or f"{from_email}:{subject}"
        already = cur.execute(
            "SELECT 1 FROM processed_replies WHERE reply_id = ?", (dedup,)).fetchone()
        if already:
            continue
        local = from_email.split("@")[0] if "@" in from_email else from_email
        is_bounce = (
            local in bounce_from
            or "mailer-daemon" in from_email
            or "delivery status" in subject.lower()
            or "message blocked" in subject.lower()
            or "undeliverable" in subject.lower()
        )
        if is_bounce:
            target = _bounced_address(body + " " + subject)
            if target:
                cur.execute(
                    "UPDATE prospects SET email_status='invalid', status='lost', updated_at=? "
                    "WHERE email=?",
                    (now_iso(), target),
                )
                cur.execute(
                    "UPDATE outbox SET error=? WHERE to_email=? AND status='sent'",
                    (f"blocked: {subject[:120]}", target),
                )
            bounces += 1
        else:
            prospect = cur.execute(
                "SELECT id FROM prospects WHERE email = ?", (from_email,)).fetchone()
            if prospect:
                prospect_id = prospect[0]
                convo = cur.execute(
                    "SELECT id, thread_json FROM conversations WHERE prospect_id = ?",
                    (prospect_id,)).fetchone()
                stamp = now_iso()
                msg = {"sender": "prospect", "content": body or subject, "timestamp": stamp}
                if convo:
                    try:
                        thread = json.loads(convo[1] or "[]")
                    except (json.JSONDecodeError, TypeError):
                        thread = []
                    thread.append(msg)
                    cur.execute(
                        "UPDATE conversations SET thread_json=?, status='replied', "
                        "stage='engaged', updated_at=? WHERE id=?",
                        (json.dumps(thread), stamp, convo[0]),
                    )
                else:
                    camp = cur.execute(
                        "SELECT campaign_id FROM outbox WHERE prospect_id=? AND status='sent' "
                        "ORDER BY sent_at DESC LIMIT 1",
                        (prospect_id,),
                    ).fetchone()
                    cur.execute(
                        """INSERT INTO conversations
                           (id, prospect_id, campaign_id, channel, thread_json,
                            intent, stage, status, created_at, updated_at)
                           VALUES (?, ?, ?, 'email', ?, '', 'engaged', 'replied', ?, ?)""",
                        (new_id(), prospect_id, camp[0] if camp else "",
                         json.dumps([msg]), stamp, stamp),
                    )
                cur.execute(
                    "UPDATE prospects SET status='replied', updated_at=? WHERE id=?",
                    (stamp, prospect_id),
                )
                replies += 1
        cur.execute(
            "INSERT OR IGNORE INTO processed_replies (reply_id) VALUES (?)", (dedup,))
    con.commit()
    try:
        conn.logout()
    except Exception:
        pass
    return {"fetched": fetched, "replies": replies, "bounces": bounces}


def main() -> None:
    env = load_dotenv()
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys=ON")
    sends = import_sends(con)
    print(f"  outbox imported {sends['added']} sent "
          f"(skipped {sends['skipped']}, new prospects {sends['prospects']})")
    inbox = import_inbox(con, env)
    if inbox.get("error"):
        print("  inbox: IMAP not configured")
    else:
        print(f"  inbox fetched {inbox['fetched']}: "
              f"{inbox['replies']} replies, {inbox['bounces']} bounces")
    n_out = con.execute("SELECT COUNT(*) FROM outbox WHERE status='sent'").fetchone()[0]
    n_convo = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    print(f"  sellbird.db now: {n_out} sent, {n_convo} conversations")
    con.close()


if __name__ == "__main__":
    main()
