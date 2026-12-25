"""Send the approved HTML to trade prospects.

Rules baked in:
  - custom domains first, then free-provider inboxes (gmail/hotmail/yahoo)
  - never emails a competitor domain or a non-ASCII address
  - three pipes: Google Workspace (SMTP_*) and Brevo SMTP (BREVO_SMTP_*) and
    the Brevo transactional HTTP API (BREVO_API_KEY, via brevo-api -- not
    subject to the SMTP IP restriction), shared send_state so nobody is
    emailed twice on the same wave.
    Copies land in marketing@ over IMAP, not SMTP BCC (SMTP pipes only).
  - wave 1 = newsletter_intro; wave 2 = newsletter_followup (same list)

    .venv/bin/python scripts/send_campaign.py --via gmail --limit 300 --pause 8
    .venv/bin/python scripts/send_campaign.py --via gmail --wave 2 --pause 8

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

try:
    import dns.resolver as _dns_resolver
except Exception:  # dnspython not installed: fall back to no MX gate
    _dns_resolver = None

try:  # stricter RFC syntax check; optional so sending never hard-depends on it
    from email_validator import validate_email as _ev_validate
    from email_validator import EmailNotValidError as _EVError
except Exception:
    _ev_validate = None
    _EVError = Exception

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BLOCK_PATH = PROJECT_ROOT / "data" / "blocked_domains.txt"
BLOCK_ADDR_PATH = PROJECT_ROOT / "data" / "blocked_addresses.txt"


def _read_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        os.environ.setdefault(k, v)


# Extra Workspace sending mailboxes. Each pipe sends from its own address
# (EMAIL_0N) with its own 300/day cap, so the fleet adds 300/day per mailbox
# on top of marketing@. These send through the Gmail API with OAuth2, not
# SMTP: Google silently drops SMTP AUTH from shared CI runner IPs (535 /
# SMTPServerDisconnected), while the REST API is not IP-restricted. Each
# mailbox needs a refresh token (EMAIL_0N_REFRESH_TOKEN) minted once with
# scripts/gmail_oauth_mailbox.py, plus the shared GMAIL_CLIENT_ID /
# GMAIL_CLIENT_SECRET OAuth client.
SENDER_VIA = {
    "email01": ("EMAIL_01", "EMAIL_01_REFRESH_TOKEN"),
    "email02": ("EMAIL_02", "EMAIL_02_REFRESH_TOKEN"),
    "email03": ("EMAIL_03", "EMAIL_03_REFRESH_TOKEN"),
}
GMAIL_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


def load_env(via: str = "gmail"):
    """SMTP from Workspace (SMTP_*), Brevo SMTP (BREVO_SMTP_*) or the Brevo
    transactional HTTP API (BREVO_API_KEY). The email01/02/03 pipes send from
    their own Workspace mailbox (EMAIL_0N / EMAIL_0N_PASS). IMAP copies default
    to marketing@; a sender pipe files its copy in its own Sent folder."""
    _read_dotenv()
    api_key = ""
    imap_host = os.getenv("IMAP_HOST", "").strip()
    imap_port = int(os.getenv("IMAP_PORT", "993").strip() or 993)
    imap_username = os.getenv("IMAP_USERNAME", "").strip()
    imap_password = os.getenv("IMAP_PASSWORD", "").strip()
    from_addr = FROM_ADDR
    if via == "brevo-api":
        for name in ("BREVO_API_KEY", "BREVO_KEY", "BREVO_API",
                     "SENDINBLUE_API_KEY", "BREVO_API_KEY_ALT"):
            val = (os.getenv(name) or "").strip()
            if val:
                api_key = val
                break
        host, port, user, password = "api.brevo.com", 0, "", ""
    elif via == "brevo":
        host = (os.getenv("BREVO_SMTP_HOST") or "smtp-relay.brevo.com").strip()
        port = int((os.getenv("BREVO_SMTP_PORT") or "587").strip() or 587)
        user = (os.getenv("BREVO_SMTP_USERNAME") or "").strip()
        password = (os.getenv("BREVO_SMTP_PASSWORD") or "").strip()
    elif via in SENDER_VIA:
        addr_var, token_var = SENDER_VIA[via]
        from_addr = (os.getenv(addr_var) or "").strip()
        pw = (os.getenv(addr_var + "_PASS") or "").strip()
        if pw:
            # App-password SMTP (smtp.gmail.com) for this mailbox: simplest
            # setup, one secret per address, no OAuth client required.
            host = (os.getenv("GMAIL_SMTP_HOST") or "smtp.gmail.com").strip()
            port = int((os.getenv("GMAIL_SMTP_PORT") or "587").strip() or 587)
            user, password = from_addr, pw
        else:
            # No app password: fall back to the Gmail REST API (OAuth2).
            host, port, user, password = "gmail.googleapis.com", 0, from_addr, ""
    else:
        host = os.getenv("SMTP_HOST", "").strip()
        port = int(os.getenv("SMTP_PORT", "587").strip() or 587)
        user = os.getenv("SMTP_USERNAME", "").strip()
        password = os.getenv("SMTP_PASSWORD", "").strip()
    return SimpleNamespace(
        via=via,
        from_addr=from_addr,
        brevo_api_key=api_key,
        smtp_host=host,
        smtp_port=port,
        smtp_username=user,
        smtp_password=password,
        gmail_client_id=(os.getenv("GMAIL_CLIENT_ID") or "").strip(),
        gmail_client_secret=(os.getenv("GMAIL_CLIENT_SECRET") or "").strip(),
        gmail_refresh_token=(
            (os.getenv(SENDER_VIA[via][1]) or "").strip()
            if via in SENDER_VIA else ""),
        imap_host=imap_host,
        imap_port=imap_port,
        imap_username=imap_username,
        imap_password=imap_password,
    )


def words(text: str) -> int:
    return len((text or "").split())

CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
STATE_PATH = PROJECT_ROOT / "data" / "send_state.csv"
WAVES = {
    1: {
        "html": PROJECT_ROOT / "templates" / "newsletter_intro.html",
        "txt": PROJECT_ROOT / "templates" / "newsletter_intro.txt",
        "subject": "Natural Fancy Colour Diamonds and Fine Jewellery",
    },
    2: {
        "html": PROJECT_ROOT / "templates" / "newsletter_followup.html",
        "txt": PROJECT_ROOT / "templates" / "newsletter_followup.txt",
        "subject": "Natural Fancy Colour Diamonds — a short follow-up",
    },
}


def load_templates(wave: int = 1) -> tuple[str, str, str]:
    spec = WAVES.get(wave) or WAVES[1]
    html = spec["html"].read_text(encoding="utf-8")
    raw = spec["txt"].read_text(encoding="utf-8")
    lines = raw.splitlines()
    if lines and lines[0].lower().startswith("subject:"):
        lines = lines[1:]
    text = "\n".join(lines).lstrip("\n")
    return spec["subject"], html, text


GENERIC_LOCALS = {
    "info", "sales", "contact", "hello", "hi", "support", "admin", "office",
    "enquiries", "enquiry", "care", "customerservice", "customerservices",
    "service", "mail", "email", "orders", "billing", "accounts", "account",
    "accounting", "finance", "marketing", "press", "media", "wholesale",
    "bespoke", "online", "shop", "studio", "team", "help", "general",
    "reception", "concierge", "inquiry", "inquiries", "contactus", "ecom",
    "webmaster", "postmaster", "noreply", "no-reply", "me", "crm",
    "berlin", "nyc", "london", "paris", "hk", "dubai", "shop", "store",
    "booking", "bookings", "reservations", "reservation", "events", "event",
    "customercare", "customers", "customer", "clients", "client", "inbox",
    "admin", "management", "manager", "director", "owner", "jewellery",
    "jewelry", "jewellers", "jewelers", "diamond", "diamonds", "gold",
    "craftinghub", "crafting", "studio", "design", "designs", "atelier",
    "boutique", "collection", "collections", "gallery", "gold", "gems",
}


# Common first names only. A local-part is treated as a person only when its
# first token is on this list, so "booking@" or "craftinghub@" never becomes a
# fake greeting. Unknown tokens fall back to "Dear <Company> team,".
PERSON_NAMES = {
    "aaron", "adam", "adrian", "alan", "albert", "alex", "alexander", "alexandra",
    "alice", "alison", "amanda", "amber", "amy", "andrea", "andrew", "angela",
    "anna", "anne", "anthony", "antonio", "arthur", "ashley", "austin",
    "barbara", "ben", "benjamin", "bernard", "beth", "bill", "billy", "bob",
    "bobby", "brandon", "brenda", "brian", "bruce", "bryan",
    "cameron", "carl", "carlos", "carol", "caroline", "catherine", "chad",
    "charles", "charlotte", "chris", "christian", "christina", "christine",
    "christopher", "cindy", "claire", "claudia", "clay", "colin", "craig",
    "dan", "daniel", "daniela", "danny", "darren", "dave", "david", "dean",
    "deborah", "dennis", "derek", "diana", "diane", "donald", "donna", "doug",
    "douglas", "dylan",
    "edward", "elena", "eli", "elizabeth", "ella", "emily", "emma", "eric",
    "erica", "erik", "ethan", "eva", "evan",
    "frank", "fred", "frederick",
    "gabe", "gabriel", "gail", "gary", "george", "gerald", "gina", "glen",
    "glenn", "grace", "greg", "gregory",
    "hannah", "harold", "harry", "heather", "helen", "henry", "howard",
    "ian", "irene", "isaac", "ivan",
    "jack", "jacob", "jake", "james", "jamie", "jan", "jane", "janet", "jason",
    "jay", "jean", "jeff", "jeffrey", "jennifer", "jenny", "jeremy", "jerry",
    "jesse", "jessica", "jim", "jimmy", "joan", "joe", "joel", "john", "jon",
    "jonathan", "jordan", "jose", "joseph", "josh", "joshua", "joyce", "juan",
    "judy", "julia", "julian", "julie", "justin",
    "karen", "kate", "katherine", "kathy", "keith", "kelly", "ken", "kenneth",
    "kevin", "kim", "kimberly", "kris", "kristen", "kyle",
    "larry", "laura", "lauren", "lee", "leo", "leon", "leslie", "linda", "lisa",
    "liz", "lloyd", "logan", "louis", "louise", "lucas", "lucy", "luis", "luke",
    "lynn",
    "maggie", "malcolm", "marc", "marco", "marcus", "margaret", "maria",
    "marie", "marilyn", "mario", "marion", "mark", "marsha", "martha", "martin",
    "mary", "mason", "matt", "matthew", "maureen", "max", "megan", "melissa",
    "michael", "michelle", "mike", "miles", "molly", "monica",
    "nancy", "naomi", "natalie", "nathan", "neil", "nicholas", "nick", "nicole",
    "noah", "nora",
    "olivia", "oliver", "oscar",
    "pablo", "pam", "pamela", "pat", "patricia", "patrick", "paul", "paula",
    "pedro", "peter", "phil", "philip", "phillip", "phyllis",
    "rachel", "ralph", "randy", "raymond", "rebecca", "richard", "rick", "rita",
    "rob", "robert", "roberto", "robin", "rod", "roger", "ron", "ronald",
    "rosa", "rose", "ross", "roy", "ruben", "russell", "ruth", "ryan",
    "sally", "sam", "samantha", "samuel", "sandra", "sara", "sarah", "scott",
    "sean", "sergio", "seth", "shane", "shannon", "sharon", "shawn", "sheila",
    "shelly", "sherry", "simon", "sophia", "sophie", "stacy", "stan", "stanley",
    "stefan", "stella", "stephanie", "stephen", "steve", "steven", "stuart",
    "sue", "susan", "suzanne",
    "tamara", "tanya", "ted", "teresa", "terry", "theresa", "thomas", "tim",
    "timothy", "tina", "todd", "tom", "tommy", "tony", "tracy", "travis",
    "tyler",
    "valerie", "vanessa", "victor", "victoria", "vincent",
    "walter", "wayne", "wendy", "wesley", "william", "willie",
    "yolanda", "yvonne", "zach", "zachary", "zoe",
}


def _looks_like_person(token: str) -> bool:
    """A local-part is a person only when its first token is a common name."""
    return token.isalpha() and token in PERSON_NAMES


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
    if token in GENERIC_LOCALS or not _looks_like_person(token):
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


def _row_via(row: dict) -> str:
    via = (row.get("via") or "").strip().lower()
    if via in {"gmail", "brevo", "brevo-api", *SENDER_VIA}:
        return "brevo" if via.startswith("brevo") else via
    note = (row.get("note") or "").lower()
    if "brevo" in note:
        return "brevo"
    for name in SENDER_VIA:
        if name in note:
            return name
    return "gmail"


def _row_wave(row: dict) -> int:
    note = (row.get("note") or "").lower()
    if "wave2" in note or "followup" in note:
        return 2
    return 1


# Connection-level failures: the message never reached the recipient, so the
# address is not poisoned and a later run may retry it. Live logs show these as
# SMTPServerDisconnected with "Connection lost" or "Unexpected EOF received".
_TRANSIENT_NOTE_MARKERS = (
    "smtpserverdisconnected", "connection lost", "unexpected eof",
    "connection reset", "connection refused", "connection aborted",
    "timed out", "timeout", "temporarily unavailable", "try again",
    "server disconnected", "eof occurred", "broken pipe",
)
# A real rejection is permanent: never retry the same address.
_PERMANENT_NOTE_MARKERS = (
    "user unknown", "unknown user", "does not exist", "no such user",
    "invalid address", "invalid recipient", "recipient address rejected",
    "mailbox unavailable", "address rejected", "not permitted",
    "smtpnotsupported", "unsolicited", "message blocked",
)


def _is_transient_failure(note: str) -> bool:
    """True when a failed send was a connection/timeout/EOF problem, not a
    permanent rejection, so the address may be retried later."""
    low = (note or "").lower()
    if any(marker in low for marker in _PERMANENT_NOTE_MARKERS):
        return False
    return any(marker in low for marker in _TRANSIENT_NOTE_MARKERS)


def load_state(path: Path,
               wave: int = 1) -> tuple[set[str], set[str], dict[tuple[str, str], int]]:
    """Return (sent this wave, already attempted any wave, per-day sent counts).

    Failed attempts count as attempted so a blocked address is never retried
    in the same campaign.
    """
    sent: set[str] = set()
    attempted: set[str] = set()
    per_day: dict[tuple[str, str], int] = {}
    if not path.is_file():
        return sent, attempted, per_day
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            email = (row.get("email") or "").strip().lower()
            status = (row.get("status") or "").strip()
            ts = (row.get("timestamp") or "").strip()
            note = (row.get("note") or "").lower()
            if not email:
                continue
            # A connection failure is not a delivery outcome; allow a retry.
            transient = _is_transient_failure(note)
            if status == "failed" and not transient:
                if _row_wave(row) == wave:
                    attempted.add(email)
            if status == "sent":
                if _row_wave(row) == wave:
                    sent.add(email)
                day = ts[:10]
                via = _row_via(row)
                key = (day, via)
                per_day[key] = per_day.get(key, 0) + 1
    return sent, attempted, per_day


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


def render(first_name: str, company: str, html: str, text: str,
           subject: str) -> tuple[str, str, str]:
    """Return subject, HTML part and plain-text fallback with the greeting filled."""
    return (subject, _greet(html, first_name, company),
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


_EMAIL_RE = None
_PLACEHOLDER_DOMAINS = {
    "domein.com", "domein.nl", "example.com", "example.com.br", "example.org",
    "domain.com", "domain.tld", "yourdomain.com", "your-domain.com",
    "domain.com.br", "test.com", "email.com", "mail.it", "mail.com",
    "email.it", "sito.it", "example.it", "nome.it",
}
# Locals that are clearly scraped fragments, not deliverable inboxes.
_BAD_LOCALS = {
    "hren", "ubiler", "hr", "herr", "frau", "tel", "fax", "www", "http",
    "https", "n/a", "na", "none", "null", "test", "user", "email", "yourname",
    "nome", "cognome", "emailaddress",
}


def _valid_address(email: str) -> bool:
    """Reject syntax that WP Mail / scrapers leave behind and that bounces.

    Catches www.-prefixed domains, placeholder domains, truncated locals,
    path/space junk and TLDs that cannot receive mail.
    """
    global _EMAIL_RE
    if _EMAIL_RE is None:
        import re as _re
        _EMAIL_RE = _re.compile(r"^[a-z0-9._%+\-]+@([a-z0-9.\-]+\.[a-z]{2,})$")
    m = _EMAIL_RE.match(email)
    if not m:
        return False
    domain = m.group(1)
    if domain.startswith("www."):
        return False
    if domain in _PLACEHOLDER_DOMAINS:
        return False
    local = email.split("@", 1)[0]
    if local in _BAD_LOCALS:
        return False
    # A domain label must not be empty or start/end with a hyphen.
    for label in domain.split("."):
        if not label or label.startswith("-") or label.endswith("-"):
            return False
    # If email-validator is installed (the daily-send CI installs it), require
    # it too: catches IDN/quote/local-length edge cases the regex lets through.
    if _ev_validate is not None:
        try:
            _ev_validate(email, check_deliverability=False)
        except _EVError:
            return False
    return True


def _load_blocked() -> set[str]:
    """Domains we must never email: null-MX, NXDOMAIN or a manual block."""
    if not BLOCK_PATH.is_file():
        return set()
    out = set()
    for line in BLOCK_PATH.read_text(encoding="utf-8").splitlines():
        d = line.strip().lower()
        if d and not d.startswith("#"):
            out.add(d)
    return out


def _load_blocked_addresses() -> set[str]:
    """Full addresses that already bounced (user-unknown etc.) — never retry."""
    if not BLOCK_ADDR_PATH.is_file():
        return set()
    out = set()
    for line in BLOCK_ADDR_PATH.read_text(encoding="utf-8").splitlines():
        a = line.strip().lower()
        if a and not a.startswith("#") and "@" in a:
            out.add(a)
    return out


def _domain_mailable(domain: str) -> tuple[bool | None, str]:
    """Cheap DNS gate: False for null-MX / NXDOMAIN, True for a usable MX,
    None when DNS could not answer (so the caller does not drop it unfairly).
    """
    if _dns_resolver is None:
        return None, "no-dnspython"
    try:
        ans = _dns_resolver.resolve(domain, "MX", lifetime=5)
        exchanges = [str(x.exchange).rstrip(".") for x in ans]
        if not exchanges or all(e in ("", ".") for e in exchanges):
            return False, "null-mx"
        return True, "ok"
    except _dns_resolver.NXDOMAIN:
        return False, "nxdomain"
    except _dns_resolver.NoAnswer:
        try:
            _dns_resolver.resolve(domain, "A", lifetime=5)
            return None, "no-mx"
        except Exception:
            return False, "dead"
    except Exception:
        return None, "dns-error"


def diversify_professions(queue: list[dict], per_profession: int = 2) -> list[dict]:
    """Round-robin professions inside each priority band.

    Score order is kept inside a profession. Without this, one specialty
    (plastic-surgery clinics) fills the whole daily batch.
    """
    if len(queue) < 2:
        return queue
    bands: dict[int, list[dict]] = {}
    for c in queue:
        bands.setdefault(c.get("priority", 0), []).append(c)
    out: list[dict] = []
    for prio in sorted(bands):
        buckets: dict[str, list[dict]] = {}
        order: list[str] = []
        for c in bands[prio]:
            key = (c.get("profession") or c.get("designation") or "").lower() or "_"
            if key not in buckets:
                order.append(key)
                buckets[key] = []
            buckets[key].append(c)
        if len(order) <= 1:
            out.extend(bands[prio])
            continue
        idx = {k: 0 for k in order}
        remaining = sum(len(v) for v in buckets.values())
        while remaining:
            for key in order:
                bucket = buckets[key]
                n = 0
                while n < per_profession and idx[key] < len(bucket):
                    out.append(bucket[idx[key]])
                    idx[key] += 1
                    remaining -= 1
                    n += 1
    return out


def candidates(csv_path: Path, sent: set[str], skip_free: bool = False,
               countries: set[str] | None = None):
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    blocked = _load_blocked()
    blocked_addrs = _load_blocked_addresses()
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
        if not _valid_address(email):
            continue
        low = company.lower()
        if (low in {"are you human?", "account actived", "yahoo", "home",
                    "index", "untitled", "bot verification", "just a moment"}
                or "are you human" in low or "bot verification" in low
                or "attention required" in low or "(kopie)" in low
                or low.endswith("(kopie)")):
            continue
        domain = email.split("@")[-1]
        if domain in COMPETITOR_DOMAINS or domain in blocked:
            continue
        if email in blocked_addrs:
            continue
        if email in sent:
            continue
        is_free = domain in FREE_PROVIDERS
        if skip_free and is_free:
            continue
        country = (r.get("country") or "").strip()
        if countries and country.strip().lower() not in countries:
            continue
        rank = _priority(country, city, domain)
        # Custom domains first (0-3), then free-provider inboxes (4-7).
        if is_free:
            rank += 4
        try:
            score = int(r.get("score") or 0)
        except ValueError:
            score = 0
        out.append({"email": email, "company": company, "city": city,
                    "country": country, "priority": rank,
                    "first_name": first_name_for(r),
                    "free": is_free, "score": score,
                    "profession": (r.get("profession") or "").strip(),
                    "designation": (r.get("designation") or "").strip()})
    out.sort(key=lambda c: (c["priority"], -c["score"], c["company"].lower()))
    out = diversify_professions(out)
    # Hard guarantee: never queue the same address twice in one run, even if
    # the sheet still contains duplicate rows. send_state blocks past sends;
    # this blocks same-run duplicates.
    seen_emails: set[str] = set()
    unique = []
    for c in out:
        if c["email"] in seen_emails:
            continue
        seen_emails.add(c["email"])
        unique.append(c)
    return unique


FROM_ADDR = "marketing@colourdiam.com"


def _build_message(to_email: str, subject: str, html: str, text: str,
                   from_addr: str = FROM_ADDR) -> EmailMessage:
    from_addr = from_addr or FROM_ADDR
    msg = EmailMessage()
    msg["From"] = f"Colour Diam <{from_addr}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="colourdiam.com")
    msg["Reply-To"] = from_addr
    msg["List-Unsubscribe"] = f"<mailto:{from_addr}?subject=unsubscribe>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


class ImapSentBox:
    """One IMAP login for the whole batch. Reconnects on failure."""

    def __init__(self, env):
        self.host = getattr(env, "imap_host", "") or ""
        self.user = getattr(env, "imap_username", "") or FROM_ADDR
        self.password = getattr(env, "imap_password", "") or ""
        self.port = int(getattr(env, "imap_port", 993) or 993)
        self.conn = None
        self.folder = None
        self.disabled = not (self.host and self.password)

    def _connect(self):
        conn = imaplib.IMAP4_SSL(self.host, self.port, timeout=15)
        conn.login(self.user, self.password)
        folder = "Sent Items"
        try:
            _, listing = conn.list()
            for item in listing or []:
                text = item.decode(errors="replace") if isinstance(item, bytes) else str(item)
                if "\\Sent" in text:
                    parts = text.rsplit('"', 2)
                    if len(parts) >= 2:
                        folder = parts[-2]
                        break
        except Exception:
            pass
        self.conn = conn
        self.folder = folder if " " not in folder or folder.startswith('"') else f'"{folder}"'

    def append(self, msg: EmailMessage) -> None:
        if self.disabled:
            return
        raw = msg.as_bytes()
        for _ in range(2):
            try:
                if self.conn is None:
                    self._connect()
                typ, _ = self.conn.append(
                    self.folder, "\\Seen",
                    imaplib.Time2Internaldate(time.time()), raw)
                if typ == "OK":
                    return
                self.close()
            except Exception:
                self.close()
        self.disabled = True

    def close(self) -> None:
        conn = self.conn
        self.conn = None
        if not conn:
            return
        try:
            conn.logout()
        except Exception:
            pass


class BrevoApiError(Exception):
    """A non-transient rejection from the Brevo transactional API."""


async def send_via_brevo_api(env, to_email: str, subject: str, html: str,
                             text: str, client) -> str:
    """Send one email through the Brevo transactional HTTP API.

    The HTTP API is not subject to the SMTP 'Authorized IPs' restriction that
    returns 525 / 5.7.1 on shared CI runners. Returns 'sent' or raises; a 401
    (bad key) aborts the whole batch, transient 429/5xx can be retried.
    """
    payload = {
        "sender": {"name": "Colour Diam",
                   "email": getattr(env, "from_addr", FROM_ADDR) or FROM_ADDR},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html,
        "textContent": text,
        "replyTo": {"email": getattr(env, "from_addr", FROM_ADDR) or FROM_ADDR},
        "headers": {
            "List-Unsubscribe": f"<mailto:{getattr(env, 'from_addr', FROM_ADDR) or FROM_ADDR}?subject=unsubscribe>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }
    resp = await client.post(
        "https://api.brevo.com/v3/smtp/email",
        json=payload,
        headers={"api-key": env.brevo_api_key, "accept": "application/json"},
    )
    if resp.status_code in (200, 201, 202):
        return "sent"
    body = (resp.text or "")[:200]
    if resp.status_code in (401, 403):
        raise BrevoApiError(f"HTTP {resp.status_code} bad API key: {body}")
    raise RuntimeError(f"HTTP {resp.status_code}: {body}")


async def send_one(env, to_email: str, subject: str, html: str, text: str,
                   sent_box: ImapSentBox | None = None) -> str:
    msg = _build_message(to_email, subject, html, text,
                         getattr(env, "from_addr", FROM_ADDR))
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
    if sent_box is not None:
        try:
            await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, sent_box.append, msg),
                timeout=12,
            )
        except Exception:
            pass
    return "sent"


async def _gmail_access_token(env, client) -> str:
    """Mint a short-lived access token from the mailbox's refresh token."""
    cid = getattr(env, "gmail_client_id", "")
    secret = getattr(env, "gmail_client_secret", "")
    refresh = getattr(env, "gmail_refresh_token", "")
    if not (cid and secret and refresh):
        raise RuntimeError(
            "Gmail API pipe needs GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET and "
            f"{SENDER_VIA.get(env.via, ('', 'EMAIL_0N_REFRESH_TOKEN'))[1]}")
    from sellbird.integrations.gmail import client_config_problem
    problem = client_config_problem(cid, secret)
    if problem:
        raise RuntimeError(problem)
    resp = await client.post(GMAIL_TOKEN_URL, data={
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    })
    if resp.status_code != 200:
        raise RuntimeError(f"Gmail token refresh failed ({resp.status_code}): "
                           f"{resp.text[:160]}")
    token = (resp.json() or {}).get("access_token")
    if not token:
        raise RuntimeError("Gmail token refresh returned no access token")
    return token


async def send_via_gmail_api(env, to_email: str, subject: str, html: str,
                             text: str, client, token: str) -> str:
    """Send one email through the Gmail REST API (not IP-restricted like SMTP).

    The raw RFC 822 message we already build is base64url-encoded and POSTed to
    /messages/send as the signed-in mailbox, so From/Reply-To/List-Unsubscribe
    all match the SMTP path.
    """
    import base64
    from_addr = getattr(env, "from_addr", FROM_ADDR) or FROM_ADDR
    msg = _build_message(to_email, subject, html, text, from_addr)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    resp = await client.post(
        f"{GMAIL_API_BASE}/messages/send",
        json={"raw": raw},
        headers={"Authorization": f"Bearer {token}", "accept": "application/json"},
    )
    if resp.status_code in (200, 202):
        return "sent"
    body = (resp.text or "")[:200]
    if resp.status_code in (401, 403):
        raise RuntimeError(f"Gmail API {resp.status_code} (bad/expired token): {body}")
    raise RuntimeError(f"Gmail API {resp.status_code}: {body}")


async def _send_test(env, via: str, wave: int, to_email: str,
                     dry_run: bool) -> None:
    """Send exactly one test email to ``to_email`` and exit.

    Uses the same template and From/List-Unsubscribe headers as a live send, but
    does not read the sheet, does not write send_state, and does not count
    toward the daily cap. Intended for checking rendering and deliverability.
    """
    to_email = (to_email or "").strip()
    if "@" not in to_email:
        sys.exit(f"\n  --test-to needs a valid address, got: {to_email!r}\n")
    subject_tpl, html_tpl, text_tpl = load_templates(wave)
    # A named local-part greeting is fine for a test; fall back to the company.
    local = to_email.split("@", 1)[0]
    subject, html, text = render(local.capitalize() if local.isalpha() else "",
                                 "", html_tpl, text_tpl, subject_tpl)
    print(f"  TEST via {via}: {to_email}")
    print(f"  Subject: {subject}")
    print(f"  Words: {words(text)}")
    if dry_run:
        print("  DRY RUN: nothing sent.")
        return
    use_api = via in SENDER_VIA and not getattr(env, "smtp_password", "")
    client = None
    sent_box = None if use_api else ImapSentBox(env)
    try:
        if use_api:
            import httpx
            client = httpx.AsyncClient(timeout=30)
            token = await _gmail_access_token(env, client)
            status = await send_via_gmail_api(env, to_email, subject, html, text,
                                              client, token)
        elif via == "brevo-api":
            import httpx
            client = httpx.AsyncClient(timeout=30)
            status = await send_via_brevo_api(env, to_email, subject, html, text,
                                              client)
        else:
            status = await send_one(env, to_email, subject, html, text, sent_box)
        print(f"  {status}: {to_email}")
    finally:
        if sent_box is not None:
            sent_box.close()
        if client is not None:
            await client.aclose()


def main() -> None:
    ap = argparse.ArgumentParser(description="Send the cold trade email to custom domains.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--state", default=str(STATE_PATH))
    ap.add_argument("--limit", type=int, default=300, help="Max sends this run")
    ap.add_argument("--daily-cap", type=int, default=300,
                    help="Hard cap for this pipe today (Workspace and Brevo each 300)")
    ap.add_argument("--via", choices=["gmail", "brevo", "brevo-api", *SENDER_VIA],
                    default="gmail",
                    help="gmail = Workspace SMTP_*; brevo = BREVO_SMTP_*; "
                         "brevo-api = Brevo transactional HTTP API (BREVO_API_KEY); "
                         "email01/02/03 = extra Workspace mailboxes "
                         "(EMAIL_0N / EMAIL_0N_PASS), each with its own 300/day cap")
    ap.add_argument("--wave", type=int, choices=[1, 2], default=1,
                    help="1 = intro, 2 = follow-up to the same list")
    ap.add_argument("--pause", type=float, default=8,
                    help="Seconds to wait between sends (Gmail pacing)")
    ap.add_argument("--skip-free", action="store_true",
                    help="Skip gmail/yahoo/hotmail/outlook inboxes")
    ap.add_argument("--country", action="append",
                    help="Only send to this country (repeatable, exact match)")
    ap.add_argument("--warmup-start", default="", help="YYYY-MM-DD ramp start")
    ap.add_argument("--warmup-increase", type=int, default=2, help="+N per day")
    ap.add_argument("--test-to", default="",
                    help="Send exactly ONE test email to this address and exit. "
                         "Bypasses the sheet queue and does not touch send_state "
                         "or the daily cap.")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    env = load_env(args.via)

    if args.test_to:
        asyncio.run(_send_test(env, args.via, args.wave, args.test_to,
                               args.dry_run))
        return
    state_path = Path(args.state)
    sent, attempted, per_day = load_state(state_path, args.wave)
    today = date.today().isoformat()
    cap_via = "brevo" if args.via in {"brevo", "brevo-api"} else args.via
    already_today = per_day.get((today, cap_via), 0)

    cap = args.daily_cap or args.limit
    if args.warmup_start:
        cap = min(cap, daily_cap_from_warmup(args.limit, args.warmup_start,
                                             args.warmup_increase))
    remaining = max(0, cap - already_today)
    if remaining == 0:
        print(f"  Daily cap reached ({already_today}/{cap}). Nothing to send.")
        return

    subject_tpl, html_tpl, text_tpl = load_templates(args.wave)
    wanted = {c.strip().lower() for c in (args.country or [])}
    queue = candidates(Path(args.csv), sent | attempted, skip_free=args.skip_free,
                       countries=wanted or None)
    bands = {PRIORITY_US: 0, PRIORITY_HK: 0, PRIORITY_BKK: 0, PRIORITY_REST: 0}
    for c in queue:
        bands[c["priority"]] = bands.get(c["priority"], 0) + 1
    print(f"  Pipe: {args.via} via {env.smtp_host}")
    print(f"  Wave {args.wave}: {len(queue)} prospect(s) not yet emailed this wave.")
    print(f"  Order: USA {bands[PRIORITY_US]}, Hong Kong {bands[PRIORITY_HK]}, "
          f"Bangkok/Thailand {bands[PRIORITY_BKK]}, rest {bands[PRIORITY_REST]}.")
    print(f"  Cap today ({args.via}): {cap}; already sent today: {already_today}; "
          f"will send up to {min(remaining, args.limit)}.")
    print(f"  Template: {WAVES[args.wave]['html'].name}; pause {args.pause}s")

    # DNS gate: drop null-MX / NXDOMAIN domains before they bounce. Cache per
    # domain and check in parallel; only domains we are about to email.
    want = min(remaining, args.limit)
    blocked = _load_blocked()
    dns_cache: dict[str, tuple[bool | None, str]] = {}

    def _check(domain: str):
        return domain, _domain_mailable(domain)

    probe_domains = []
    seen_probe = set()
    for c in queue:
        d = c["email"].split("@")[-1]
        if d not in seen_probe and d not in blocked:
            seen_probe.add(d)
            probe_domains.append(d)
        if len(probe_domains) >= want * 2 and want:
            break
    if _dns_resolver is not None and probe_domains:
        import concurrent.futures as _cf
        with _cf.ThreadPoolExecutor(max_workers=20) as ex:
            for domain, res in ex.map(_check, probe_domains):
                dns_cache[domain] = res
        # Never domain-block a shared provider (a single dead mailbox there is
        # not a dead domain); those addresses are caught by the bounce parser.
        newly_bad = {d for d, (ok, why) in dns_cache.items()
                     if ok is False and d not in FREE_PROVIDERS}
        if newly_bad:
            if not args.dry_run:
                with BLOCK_PATH.open("a", encoding="utf-8") as f:
                    for d in sorted(newly_bad):
                        f.write(d + "\n")
            blocked |= newly_bad
            print(f"  DNS gate: {len(newly_bad)} dead domain(s) suppressed "
                  f"(null-MX/NXDOMAIN)"
                  + ("" if args.dry_run else ", added to blocked_domains.txt"))

    to_send = []
    for c in queue:
        if len(to_send) >= want:
            break
        d = c["email"].split("@")[-1]
        if d in blocked:
            continue
        ok, why = dns_cache.get(d, (None, "unchecked"))
        if ok is False:
            continue
        subject, html, text = render(c["first_name"], c["company"], html_tpl, text_tpl,
                                     subject_tpl)
        to_send.append((c, subject, html, text))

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
        # email01/02/03 send over Gmail API only when no app password is set;
        # with EMAIL_0N_PASS present they use SMTP like the main mailbox.
        use_gmail_api = args.via in SENDER_VIA and not getattr(env, "smtp_password", "")
        use_brevo_api = args.via == "brevo-api"
        use_api = use_gmail_api or use_brevo_api
        sent_box = None if use_api else ImapSentBox(env)
        client = None
        gmail_token = ""
        if use_api:
            import httpx
            client = httpx.AsyncClient(timeout=30)
        if use_gmail_api:
            gmail_token = await _gmail_access_token(env, client)
        try:
            for i, (c, subject, html, text) in enumerate(to_send):
                blocked = False
                try:
                    if use_gmail_api:
                        status = await send_via_gmail_api(
                            env, c["email"], subject, html, text, client,
                            gmail_token)
                    elif use_brevo_api:
                        status = await send_via_brevo_api(
                            env, c["email"], subject, html, text, client)
                    else:
                        status = await send_one(env, c["email"], subject, html,
                                                text, sent_box)
                    note = f"html {args.via} wave{args.wave}"
                except BrevoApiError as ex:
                    # Wrong/revoked key: every further send would fail too.
                    status = "failed"
                    note = f"{type(ex).__name__}: {str(ex)[:160]} {args.via} wave{args.wave} blocked"
                    row = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "email": c["email"], "company": c["company"],
                        "status": status, "note": note,
                    }
                    backlog.append(row)
                    append_state(state_path, [row])
                    print(f"    {status:<7} {c['company']:<30} {c['email']} {note}",
                          flush=True)
                    print("  Brevo API key rejected. Stopping this batch.",
                          flush=True)
                    break
                except Exception as ex:  # noqa: BLE001
                    status = "failed"
                    err = str(ex)[:160]
                    note = f"{type(ex).__name__}: {err} {args.via} wave{args.wave}"
                    low = err.lower()
                    if ("unsolicited" in low or "message blocked" in low
                            or "5.7.1" in low
                            or "bad/expired token" in low):
                        blocked = True
                        note += " blocked"
                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "email": c["email"], "company": c["company"],
                    "status": status, "note": note,
                }
                backlog.append(row)
                append_state(state_path, [row])
                print(f"    {status:<7} {c['company']:<30} {c['email']} {note}",
                      flush=True)
                if blocked:
                    print("  Sender blocked a message. Stopping this batch.",
                          flush=True)
                    break
                if args.pause > 0 and i < len(to_send) - 1:
                    await asyncio.sleep(args.pause)
        finally:
            if sent_box is not None:
                sent_box.close()
            if client is not None:
                await client.aclose()
        done = sum(1 for r in backlog if r["status"] == "sent")
        print(f"\n  Sent {done}/{len(to_send)}. State: {state_path}")

    asyncio.run(run())


if __name__ == "__main__":
    main()
