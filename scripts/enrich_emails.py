"""Enrich prospects with published email addresses from their websites.

OpenStreetMap rarely carries an email, but most jewellers publish one on their
contact page. This reads the prospect CSV, fetches each company's website
(from the address column when it is a URL, or by guessing the domain from the
name), and fills the "email address" column with the first real address it
finds. It only writes addresses the site actually publishes. Nothing is
invented.

    .venv/bin/python scripts/enrich_emails.py --dry-run
    .venv/bin/python scripts/enrich_emails.py --limit 50

The website column is not in the sheet, so pass --websites FILE (a CSV of
company,website) to enrich from a known list, or let the script guess domains.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram", "website"]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_WEBSITE = HEADER.index("website")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Addresses that are never a real person's inbox.
JUNK_EMAIL = re.compile(
    r"(example\.|sentry|wixpress|@2x|\.png$|\.jpg$|\.jpeg$|\.gif$|\.webp$|"
    r"\.svg$|\.css$|\.js$|domain\.com|email\.com$|yourdomain|sentry\.io)",
    re.I,
)
CONTACT_PATHS = ["", "/contact", "/contact-us", "/contactus", "/about",
                 "/about-us", "/pages/contact", "/pages/contact-us"]
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}


def slug_candidates(name: str) -> list[str]:
    """Guess likely domains from a company name (used only when no URL given)."""
    base = re.sub(r"[^a-z0-9 ]", "", name.lower())
    words = [w for w in base.split() if w not in {
        "the", "and", "of", "co", "ltd", "limited", "inc", "llc", "corp",
        "company", "jewellery", "jewelry", "jewellers", "jewelers", "jewels",
        "fine", "goldsmith", "atelier", "boutique"}]
    if not words:
        return []
    joined = "".join(words)
    hyph = "-".join(words)
    tlds = [".com", ".co.uk", ".com.hk", ".com.sg", ".co", ".ae", ".in"]
    out = []
    for tld in tlds:
        out.append(f"https://{joined}{tld}")
        if hyph != joined:
            out.append(f"https://{hyph}{tld}")
    return out


def fetch_text(client: httpx.Client, url: str) -> str:
    try:
        r = client.get(url, follow_redirects=True, timeout=12)
        if r.status_code == 200 and "text/html" in r.headers.get("content-type", ""):
            return r.text
    except Exception:  # noqa: BLE001 - dead domains are expected
        return ""
    return ""


def find_email(client: httpx.Client, base_url: str) -> str:
    """Return the first plausible published email on the site, or ''."""
    root = base_url.rstrip("/")
    for path in CONTACT_PATHS:
        html = fetch_text(client, root + path)
        if not html:
            continue
        # Prefer mailto: links.
        for m in re.finditer(r'mailto:([^"\'?>\s]+)', html, re.I):
            candidate = m.group(1).strip()
            if EMAIL_RE.fullmatch(candidate) and not JUNK_EMAIL.search(candidate):
                return candidate.lower()
        for m in EMAIL_RE.finditer(html):
            candidate = m.group(0)
            if not JUNK_EMAIL.search(candidate):
                return candidate.lower()
    return ""


def load_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def load_websites(path: Path | None) -> dict[str, str]:
    if not path or not path.is_file():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            company = (row.get("company") or row.get("company name") or "").strip()
            site = (row.get("website") or row.get("url") or "").strip()
            if company and site:
                out[company.lower()] = site
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Fill missing emails from company websites.")
    ap.add_argument("--csv", default=str(CSV_PATH), help="Prospect CSV to enrich")
    ap.add_argument("--websites", default=None,
                    help="CSV of company,website to use instead of guessing")
    ap.add_argument("--limit", type=int, default=0, help="Max rows to enrich")
    ap.add_argument("--guess", action="store_true",
                    help="Guess the domain from the company name when no website "
                         "is on file (risky: may email the wrong company)")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    ap.add_argument("--delay", type=float, default=0.5, help="Seconds between sites")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    header, rows = load_rows(csv_path)
    if header != HEADER:
        sys.exit(f"\n  Unexpected header: {header}\n  Expected: {HEADER}\n")
    websites = load_websites(Path(args.websites) if args.websites else None)

    todo = [r for r in rows if not r[COL_EMAIL].strip()]
    # Rows with a recorded website first: they are the ones we can enrich
    # without guessing a domain.
    todo.sort(key=lambda r: 0 if r[COL_WEBSITE].strip() else 1)
    if args.limit:
        todo = todo[: args.limit]
    print(f"  {len(todo)} row(s) without an email; enriching ...", file=sys.stderr)

    found = 0
    with httpx.Client(headers=HEADERS) as client:
        for row in todo:
            company = row[COL_COMPANY].strip()
            # Prefer the website OSM recorded. Only guess a domain when the
            # operator explicitly asks, since a wrong guess emails a stranger.
            site = (row[COL_WEBSITE].strip()
                    or websites.get(company.lower(), ""))
            if site:
                candidates = [site]
            elif args.guess:
                candidates = slug_candidates(company)
            else:
                print(f"    {company:<34} -> (no website on file)", file=sys.stderr)
                continue
            email = ""
            for url in candidates[:6]:
                if not url.startswith("http"):
                    url = "https://" + url
                email = find_email(client, url)
                if email:
                    break
            if email:
                row[COL_EMAIL] = email
                found += 1
                print(f"    {company:<34} -> {email}")
            else:
                print(f"    {company:<34} -> (none found)", file=sys.stderr)
            time.sleep(args.delay)

    print(f"\n  Found {found} new email(s).", file=sys.stderr)
    if args.dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return
    if not found:
        return
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print(f"  Wrote {csv_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
