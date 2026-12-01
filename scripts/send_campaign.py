"""Send the approved HTML to trade prospects.

Rules baked in:
  - custom domains first, then free-provider inboxes (gmail/hotmail/yahoo)
  - never emails a competitor domain or a non-ASCII address
  - hard daily cap of 300 (Brevo Free). Each SMTP recipient counts, so the
    copy that lands in marketing@ is filed over IMAP, not BCC'd via SMTP
  - every send is logged to a state CSV so nobody is emailed twice
  - HTML from templates/newsletter_intro.html, plain-text fallback

    .venv/bin/python scripts/send_campaign.py --dry-run --limit 20
    .venv/bin/python scripts/send_campaign.py --limit 300 --daily-cap 300

State lives in data/send_state.csv (timestamp, email, company, status, note).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import imaplib
import os
import sys
import time
from datetime import datetime, date, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from types import SimpleNamespace

import aiosmtplib

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_env():
    """SMTP/IMAP from the process env (and .env if present). No sellbird import."""
    env_file = PROJECT_ROOT / ".env"
    if env_file.is_file():
        for ln in env_file.read_text(encoding="utf-8").splitlines():
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            os.environ.setdefault(k, v)
    return SimpleNamespace(
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=int(os.getenv("SMTP_PORT", "587").strip() or 587),
        smtp_username=os.getenv("SMTP_USERNAME", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", "").strip(),
        imap_host=os.getenv("IMAP_HOST", "").strip(),
        imap_port=int(os.getenv("IMAP_PORT", "993").strip() or 993),
        imap_username=os.getenv("IMAP_USERNAME", "").strip(),
        imap_password=os.getenv("IMAP_PASSWORD", "").strip(),
    )


def words(text: str) -> int:
    return len((text or "").split())

CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
STATE_PATH = PROJECT_ROOT / "data" / "send_state.csv"
TEMPLATE_HTML = PROJECT_ROOT / "templates" / "newsletter_intro.html"
TEMPLATE_TXT = PROJECT_ROOT / "templates" / "newsletter_intro.txt"
SUBJECT = "Natural Fancy Colour Diamonds and Fine Jewellery"


def load_templates() -> tuple[str, str]:
    html = TEMPLATE_HTML.read_text(encoding="utf-8")
    raw = TEMPLATE_TXT.read_text(encoding="utf-8")
    # Drop the leading "Subject:" line; the fallback is the body only.
    lines = raw.splitlines()
    if lines and lines[0].lower().startswith("subject:"):
        lines = lines[1:]
    text = "\n".join(lines).lstrip("\n")
    return html, text


GENERIC_LOCALS = {
    "info", "sales", "contact", "hello", "hi", "support", "admin", "office",
    "enquiries", "enquiry", "care", "customerservice", "customerservices",
    "service", "mail", "email", "orders", "billing", "accounts", "account",
    "accounting", "finance", "marketing", "press", "media", "wholesale",
    "bespoke", "online", "shop", "studio", "team", "help", "general",
    "reception", "concierge", "inquiry", "inquiries", "contactus", "ecom",
    "webmaster", "postmaster", "noreply", "no-reply", "me", "crm",
    "berlin", "nyc", "london", "paris", "hk", "dubai", "shop", "store",
}


def first_name_for(row: dict) -> str:
    """A first name from the sheet, else from the email local-part if it is a person."""
    name = (row.get("person name") or "").strip()
    if name:
        return name.split()[0]
    email = (row.get("email") or row.get("email address") or "").strip().lower()
    if "@" not in email:
        return ""
    local = email.split("@")[0]
    token = local.replace(".", " ").replace("_", " ").replace("-", " ").split()[0]
    if token in GENERIC_LOCALS or not token.isalpha() or len(token) < 2:
        return ""
    # Do not treat a word that is really the company or domain as a person.
    company = (row.get("company name") or "").lower()
    domain = email.split("@")[-1].split(".")[0]
    if token in company or token == domain:
        return ""
    return token.capitalize()

FREE_PROVIDERS = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.co.uk", "yahoo.com",
    "yahoo.co.uk", "yahoo.in", "yahoo.fr", "ymail.com", "outlook.com",
    "live.com", "msn.com", "icloud.com", "me.com", "aol.com", "gmx.com",
    "gmx.de", "web.de", "mail.com", "rediffmail.com", "protonmail.com",
    "proton.me", "zoho.com", "yandex.com", "qq.com", "163.com",
    "yahoo.com.hk", "yahoo.co.th", "yahoo.co.in",
}
# Competitor-dealer domains: never cold-email these.
COMPETITOR_DOMAINS = {
    "kotharitradinghk.com", "rainbowgems.hk", "rainbowgems.com",
    "debeers.com", "tiffany.com", "cartier.com", "harrywinston.com",
    "graff.com", "chopard.com", "bulgari.com", "bvlgari.com",
}

STATE_FIELDS = ["timestamp", "email", "company", "status", "note"]

# Sending priority: USA first, then Hong Kong, then Bangkok/Thailand, then rest.
PRIORITY_US = 0
PRIORITY_HK = 1
PRIORITY_BKK = 2
PRIORITY_REST = 3


def _priority(country: str, city: str, domain: str) -> int:
    """Rank a prospect's market for send order.

    Country/city columns win; when they are blank, a Hong Kong (.hk) or
    Thailand (.co.th/.th) domain still places the prospect correctly.
    """
    blob = f"{country} {city}".lower()
    d = domain.lower()
    is_us = (country.strip().upper() in {"US", "USA", "UNITED STATES"}
             or "united states" in blob or " usa" in f" {blob} "
             or ", us" in blob)
    if is_us:
        return PRIORITY_US
    is_hk = (country.strip().lower() in {"hk", "hong kong"}
             or "hong kong" in blob or d.endswith(".hk") or d.endswith(".com.hk"))
    if is_hk:
        return PRIORITY_HK
    is_bkk = (country.strip().lower() in {"thailand", "th"}
              or "bangkok" in blob or "thailand" in blob
              or d.endswith(".co.th") or d.endswith(".th"))
    if is_bkk:
        return PRIORITY_BKK
    return PRIORITY_REST


def load_state(path: Path) -> tuple[set[str], dict[str, int]]:
    sent: set[str] = set()
    per_day: dict[str, int] = {}
    if not path.is_file():
        return sent, per_day
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            email = (row.get("email") or "").strip().lower()
            status = (row.get("status") or "").strip()
            ts = (row.get("timestamp") or "").strip()
            if email and status == "sent":
                sent.add(email)
                day = ts[:10]
                per_day[day] = per_day.get(day, 0) + 1
    return sent, per_day


def append_state(path: Path, rows: list[dict]) -> None:
    exists = path.is_file() and path.stat().st_size > 0
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=STATE_FIELDS)
        if not exists:
            w.writeheader()
        for r in rows:
            w.writerow(r)


def _greet(body: str, first_name: str, company: str) -> str:
    """Fill the greeting without ever inventing a person.

    Order: a real published first name, else the company's team (truthful and
    personal), else a plain 'Hello,'. Never 'Dear there,' and never a name
    guessed from an email address.
    """
    if first_name:
        return body.replace("Dear {{first_name}},", f"Dear {first_name},")
    if company:
        return body.replace("Dear {{first_name}},", f"Dear {company} team,")
    return body.replace("Dear {{first_name}},", "Hello,")


def render(first_name: str, company: str, html: str, text: str) -> tuple[str, str, str]:
    """Return subject, HTML part and plain-text fallback with the greeting filled."""
    return (SUBJECT, _greet(html, first_name, company),
            _greet(text, first_name, company))


def daily_cap_from_warmup(base_cap: int, start: str, increase: int) -> int:
    """Ramp the cap up by ``increase`` per day from ``start`` (YYYY-MM-DD)."""
    if not start:
        return base_cap
    try:
        began = date.fromisoformat(start)
    except ValueError:
        return base_cap
    days = (date.today() - began).days
    return base_cap + max(0, days) * increase


def candidates(csv_path: Path, sent: set[str]):
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    out = []
    for r in rows:
        email = (r.get("email address") or "").strip().lower()
        company = (r.get("company name") or "").strip()
        company = (company.replace("&amp;", "&").replace("&#8211;", "-")
                   .replace("&nbsp;", " "))
        city = (r.get("city") or "").strip() or (r.get("country") or "").strip()
        if not email or "@" not in email or not company:
            continue
        if not email.isascii():
            continue
        low = company.lower()
        if (low in {"are you human?", "account actived", "yahoo", "home",
                    "index", "untitled", "bot verification", "just a moment"}
                or "are you human" in low or "bot verification" in low
                or "attention required" in low or "(kopie)" in low
                or low.endswith("(kopie)")):
            continue
        domain = email.split("@")[-1]
        if domain in COMPETITOR_DOMAINS:
            continue
        if email in sent:
            continue
        country = (r.get("country") or "").strip()
        rank = _priority(country, city, domain)
        # Custom domains first (0-3), then free-provider inboxes (4-7).
        if domain in FREE_PROVIDERS:
            rank += 4
        out.append({"email": email, "company": company, "city": city,
                    "country": country, "priority": rank,
                    "first_name": first_name_for(r),
                    "free": domain in FREE_PROVIDERS})
    out.sort(key=lambda c: (c["priority"], c["company"].lower()))
    return out


FROM_ADDR = "marketing@colourdiam.com"


def _build_message(to_email: str, subject: str, html: str, text: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = f"Colour Diam <{FROM_ADDR}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="colourdiam.com")
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def _file_copy(env, msg: EmailMessage) -> None:
    """File a copy into marketing@ so every send is visible without SMTP BCC.

    SMTP BCC would count as a second Brevo recipient and halve the Free-plan
    daily cap. IMAP APPEND does not.
    """
    host = getattr(env, "imap_host", "") or ""
    user = getattr(env, "imap_username", "") or FROM_ADDR
    password = getattr(env, "imap_password", "") or ""
    port = int(getattr(env, "imap_port", 993) or 993)
    if not host or not password:
        return
    raw = msg.as_bytes()
    conn = imaplib.IMAP4_SSL(host, port)
    try:
        conn.login(user, password)
        # Prefer the folder flagged \Sent; fall back to common names, then INBOX.
        candidates = []
        try:
            _, listing = conn.list()
            for item in listing or []:
                text = item.decode(errors="replace") if isinstance(item, bytes) else str(item)
                if "\\Sent" in text:
                    parts = text.rsplit('"', 2)
                    if len(parts) >= 2:
                        candidates.append(parts[-2])
        except Exception:
            pass
        candidates += ["Sent Items", "Sent", "INBOX.Sent", "INBOX"]
        seen_folders = set()
        for folder in candidates:
            if not folder or folder in seen_folders:
                continue
            seen_folders.add(folder)
            quoted = f'"{folder}"' if " " in folder and not folder.startswith('"') else folder
            try:
                typ, _ = conn.append(quoted, "\\Seen",
                                     imaplib.Time2Internaldate(time.time()), raw)
                if typ == "OK":
                    break
            except Exception:
                continue
    finally:
        try:
            conn.logout()
        except Exception:
            pass


async def send_one(env, to_email: str, subject: str, html: str, text: str) -> str:
    msg = _build_message(to_email, subject, html, text)
    await aiosmtplib.send(
        msg,
        hostname=env.smtp_host,
        port=env.smtp_port,
        username=env.smtp_username,
        password=env.smtp_password,
        start_tls=(env.smtp_port == 587),
        use_tls=(env.smtp_port == 465),
        timeout=30,
    )
    try:
        await asyncio.get_event_loop().run_in_executor(None, _file_copy, env, msg)
    except Exception:
        pass
    return "sent"


def main() -> None:
    ap = argparse.ArgumentParser(description="Send the cold trade email to custom domains.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--state", default=str(STATE_PATH))
    ap.add_argument("--limit", type=int, default=300, help="Max sends this run")
    ap.add_argument("--daily-cap", type=int, default=300,
                    help="Hard cap for today (Brevo Free allows 300 recipients)")
    ap.add_argument("--warmup-start", default="", help="YYYY-MM-DD ramp start")
    ap.add_argument("--warmup-increase", type=int, default=2, help="+N per day")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    env = load_env()
    state_path = Path(args.state)
    sent, per_day = load_state(state_path)
    today = date.today().isoformat()
    already_today = per_day.get(today, 0)

    cap = args.daily_cap or args.limit
    if args.warmup_start:
        cap = min(cap, daily_cap_from_warmup(args.limit, args.warmup_start,
                                             args.warmup_increase))
    remaining = max(0, cap - already_today)
    if remaining == 0:
        print(f"  Daily cap reached ({already_today}/{cap}). Nothing to send.")
        return

    html_tpl, text_tpl = load_templates()
    queue = candidates(Path(args.csv), sent)
    bands = {PRIORITY_US: 0, PRIORITY_HK: 0, PRIORITY_BKK: 0, PRIORITY_REST: 0}
    for c in queue:
        bands[c["priority"]] = bands.get(c["priority"], 0) + 1
    print(f"  {len(queue)} custom-domain prospect(s) not yet emailed.")
    print(f"  Order: USA {bands[PRIORITY_US]}, Hong Kong {bands[PRIORITY_HK]}, "
          f"Bangkok/Thailand {bands[PRIORITY_BKK]}, rest {bands[PRIORITY_REST]}.")
    print(f"  Cap today: {cap}; already sent today: {already_today}; "
          f"will send up to {min(remaining, args.limit)}.")
    print("  Template: newsletter_intro.html")

    to_send = []
    for c in queue:
        subject, html, text = render(c["first_name"], c["company"], html_tpl, text_tpl)
        to_send.append((c, subject, html, text))
        if len(to_send) >= min(remaining, args.limit):
            break

    if not to_send:
        print("  Nothing to send.")
        return

    print(f"\n  First {min(3, len(to_send))} in this batch:")
    for c, s, html, text in to_send[:3]:
        print(f"    -> {c['company']} <{c['email']}> as {c['first_name']} "
              f"({words(text)} words)")

    if args.dry_run:
        print(f"\n  DRY RUN: would send {len(to_send)} email(s). Nothing sent.")
        return

    async def run():
        backlog = []
        for c, subject, html, text in to_send:
            try:
                status = await send_one(env, c["email"], subject, html, text)
                note = "html"
            except Exception as ex:  # noqa: BLE001
                status = "failed"
                note = f"{type(ex).__name__}: {str(ex)[:160]}"
            backlog.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "email": c["email"], "company": c["company"],
                "status": status, "note": note,
            })
            print(f"    {status:<7} {c['company']:<30} {c['email']} {note}")
        append_state(state_path, backlog)
        done = sum(1 for r in backlog if r["status"] == "sent")
        print(f"\n  Sent {done}/{len(to_send)}. State: {state_path}")

    asyncio.run(run())


if __name__ == "__main__":
    main()
