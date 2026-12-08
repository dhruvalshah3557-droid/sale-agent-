"""Scan marketing@ inbox for bounce (NDR) messages and suppress the failures.

Reads Delivery Status Notification / "Mail delivery failed" messages from the
IMAP inbox, pulls the recipient that failed and the reason, and appends hard
failures to the same block lists the sender reads:

  data/blocked_addresses.txt  one address per line (user-unknown, invalid)
  data/blocked_domains.txt    whole domain when the domain itself is dead

Transient failures (greylisting, mailbox full, timeout) are NOT suppressed,
because those addresses can still receive mail later.

    .venv/bin/python scripts/harvest_bounces.py
    .venv/bin/python scripts/harvest_bounces.py --since-days 3 --dry-run

Run it before a send (the loop does this) so new bounces are excluded.
"""

from __future__ import annotations

import argparse
import email
import imaplib
import os
import re
import sys
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BLOCK_ADDR = PROJECT_ROOT / "data" / "blocked_addresses.txt"
BLOCK_DOMAIN = PROJECT_ROOT / "data" / "blocked_domains.txt"

ADDR_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
OUR_DOMAIN = "colourdiam.com"

# Shared/freemail providers: a "domain not found" bounce on one of these almost
# always means the *mailbox* is gone, not the domain. Never block the whole
# domain — suppress just the address, or we lose every other user there.
SHARED_PROVIDERS = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.de", "hotmail.fr",
    "hotmail.it", "hotmail.es", "hotmail.co.uk", "outlook.com", "outlook.de",
    "live.com", "live.de", "live.fr", "live.it", "msn.com", "yahoo.com",
    "yahoo.de", "yahoo.fr", "yahoo.it", "yahoo.es", "yahoo.co.uk", "yahoo.co.in",
    "ymail.com", "aol.com", "aol.de", "gmx.de", "gmx.net", "gmx.at", "gmx.ch",
    "web.de", "t-online.de", "online.de", "onlinehome.de", "freenet.de",
    "arcor.de", "posteo.de", "mail.de", "mail.ru", "yandex.ru", "yandex.com",
    "icloud.com", "me.com", "mac.com", "protonmail.com", "proton.me",
    "free.fr", "orange.fr", "wanadoo.fr", "laposte.net", "sfr.fr", "bbox.fr",
    "libero.it", "virgilio.it", "tiscali.it", "alice.it", "tin.it",
    "telefonica.net", "terra.es", "hotmail.com.br", "uol.com.br", "bol.com.br",
    "qq.com", "163.com", "126.com", "sina.com", "naver.com", "daum.net",
    "hanmail.net", "rediffmail.com", "sify.com", "web.de", "bluewin.ch",
}

# Reasons that mean "never try this address again".
HARD = {
    "user_unknown": (
        "user unknown", "no such user", "unknown user", "does not exist",
        "doesn't exist", "no such recipient", "no mailbox", "invalid recipient",
        "recipient address rejected", "address rejected", "unknown recipient",
        "no such address", "user not found", "550 5.1.1", "5.1.1",
    ),
    "dead_domain": (
        "nxdomain", "domain not found", "couldn't be found", "host not found",
        "no such domain", "name or service not known", "5.1.2", "5.4.4",
        "unrouteable address", "domain couldn't be found",
    ),
    "null_mx": (
        "null mx", "does not accept email", "domain does not accept",
    ),
}
# Reasons that are temporary — do NOT suppress.
SOFT = (
    "mailbox full", "over quota", "quota exceeded", "temporarily",
    "try again", "greylist", "deferred", "timed out", "timeout",
    "connection refused", "rate limit", "4.2.2", "4.7.0", "452",
)


def _read_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        os.environ.setdefault(k, v)


def _load_lines(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip().lower()
        if s and not s.startswith("#"):
            out.add(s)
    return out


def _body_text(msg: email.message.Message) -> str:
    parts = []
    for p in msg.walk():
        ct = p.get_content_type()
        if ct in ("text/plain", "message/delivery-status", "message/rfc822"):
            try:
                parts.append(p.get_payload(decode=True).decode("utf-8", "ignore"))
            except Exception:
                pass
    return "\n".join(parts)


def _classify(body: str) -> tuple[str, str]:
    """Return (kind, reason). kind is 'address', 'domain' or 'skip'."""
    low = body.lower()
    for soft in SOFT:
        if soft in low:
            return "skip", "soft:" + soft
    for kind, needles in HARD.items():
        for n in needles:
            if n in low:
                return ("domain" if kind in ("dead_domain", "null_mx") else "address",
                        n)
    return "skip", "unknown"


def _failed_recipient(msg: email.message.Message, body: str) -> str:
    """Prefer Final-Recipient / Original-Recipient headers, else scan the body."""
    for p in msg.walk():
        if p.get_content_type() == "message/delivery-status":
            try:
                txt = p.get_payload(decode=True).decode("utf-8", "ignore")
            except Exception:
                continue
            for field in ("Final-Recipient", "Original-Recipient"):
                m = re.search(rf"{field}:\s*rfc822;\s*([^\s]+)", txt, re.I)
                if m and "@" in m.group(1):
                    return m.group(1).strip("<>").lower()
    # Fall back to the first address in the body that is not ours / a daemon.
    for a in ADDR_RE.findall(body):
        al = a.lower()
        if OUR_DOMAIN in al or "mailer-daemon" in al or "postmaster" in al:
            continue
        return al
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Harvest bounces into the block lists.")
    ap.add_argument("--since-days", type=int, default=7,
                    help="Only consider messages this recent (IMAP SINCE).")
    ap.add_argument("--limit", type=int, default=200, help="Max messages to scan.")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    _read_dotenv()
    host = os.getenv("IMAP_HOST", "").strip()
    port = int(os.getenv("IMAP_PORT", "993").strip() or 993)
    user = os.getenv("IMAP_USERNAME", "").strip()
    pw = os.getenv("IMAP_PASSWORD", "").strip()
    if not (host and user and pw):
        print("  IMAP not configured (IMAP_HOST/USERNAME/PASSWORD).", file=sys.stderr)
        return 1

    known_addr = _load_lines(BLOCK_ADDR)
    known_dom = _load_lines(BLOCK_DOMAIN)
    new_addr: dict[str, str] = {}
    new_dom: dict[str, str] = {}
    scanned = 0
    bounces = 0

    conn = imaplib.IMAP4_SSL(host, port, timeout=25)
    try:
        conn.login(user, pw)
        conn.select("INBOX")
        since = (datetime.utcnow() - timedelta(days=args.since_days)).strftime("%d-%b-%Y")
        queries = [
            f'(SINCE {since} FROM "mailer-daemon")',
            f'(SINCE {since} FROM "mail-daemon")',
            f'(SINCE {since} SUBJECT "Delivery Status Notification")',
            f'(SINCE {since} SUBJECT "Undelivered")',
            f'(SINCE {since} SUBJECT "failure")',
            f'(SINCE {since} SUBJECT "failure notice")',
        ]
        ids: set[bytes] = set()
        for q in queries:
            try:
                typ, data = conn.search(None, q)
                if typ == "OK" and data and data[0]:
                    ids.update(data[0].split())
            except Exception:
                continue
        ordered = sorted(ids, key=lambda b: int(b))[-args.limit:]
        print(f"  {len(ordered)} bounce candidate message(s) to scan", file=sys.stderr)
        for i in ordered:
            scanned += 1
            typ, d = conn.fetch(i, "(BODY.PEEK[])")
            if typ != "OK" or not d or not d[0]:
                continue
            try:
                msg = email.message_from_bytes(d[0][1])
            except Exception:
                continue
            body = _body_text(msg)
            if not body:
                continue
            kind, reason = _classify(body)
            if kind == "skip":
                continue
            addr = _failed_recipient(msg, body)
            if not addr or "@" not in addr:
                continue
            bounces += 1
            dom = addr.split("@")[-1]
            if kind == "domain" and dom not in SHARED_PROVIDERS:
                if dom and dom not in known_dom:
                    new_dom[dom] = reason
            else:
                # User-unknown, or a shared provider whose mailbox is gone:
                # suppress the single address only.
                if addr not in known_addr:
                    new_addr[addr] = reason
    finally:
        try:
            conn.logout()
        except Exception:
            pass

    print(f"  scanned {scanned}, recognised {bounces} hard bounce(s)")
    print(f"  new addresses: {len(new_addr)}, new domains: {len(new_dom)}")
    for a, r in sorted(new_addr.items())[:30]:
        print(f"    addr   {a}  ({r})")
    for d, r in sorted(new_dom.items())[:30]:
        print(f"    domain {d}  ({r})")

    if args.dry_run:
        print("  DRY RUN: nothing written.")
        return 0
    if new_addr:
        with BLOCK_ADDR.open("a", encoding="utf-8") as f:
            for a in sorted(new_addr):
                f.write(a + "\n")
    if new_dom:
        with BLOCK_DOMAIN.open("a", encoding="utf-8") as f:
            for d in sorted(new_dom):
                f.write(d + "\n")
    if new_addr or new_dom:
        print(f"  wrote {len(new_addr)} address(es), {len(new_dom)} domain(s) to block lists.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
