"""Fill Instagram and Facebook handles from a company's own website.

Instagram and Facebook forbid scraping their apps and sites, so this never
touches them. It reads only what each business publishes about itself on its
own website (the same pages enrich_emails.py reads for mailboxes) and records
the social profiles the business links there. Nothing is guessed.

It fills the "instagram" column of the prospect CSV when it is empty, and
writes every handle it finds (Instagram and Facebook) to a side CSV so the
Facebook page is kept too, since the trade sheet has no Facebook column.

    .venv/bin/python scripts/enrich_social.py --dry-run
    .venv/bin/python scripts/enrich_social.py --country Indonesia --limit 20

Writes data/social_links.csv by default (company, country, city, instagram,
facebook, source).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from enrich_emails import (
    CONTACT_PATHS,
    CSV_PATH,
    HEADERS,
    HEADER,
    PROJECT_ROOT,
    fetch_text,
    load_rows,
    load_websites,
)

COL_COMPANY = HEADER.index("company name")
COL_COUNTRY = HEADER.index("country")
COL_CITY = HEADER.index("city")
COL_INSTAGRAM = HEADER.index("instagram")
COL_WEBSITE = HEADER.index("website")
OUT_PATH = PROJECT_ROOT / "data" / "social_links.csv"

IG_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]+)", re.I)
FB_RE = re.compile(r"facebook\.com/([A-Za-z0-9_.\-]+)", re.I)

# Paths on instagram.com / facebook.com that are app chrome, not a profile.
RESERVED = {
    "p", "reel", "reels", "stories", "story", "explore", "accounts", "account",
    "tv", "share", "sharer", "sharee", "legal", "directory", "developer",
    "developers", "about", "privacy", "terms", "help", "api", "oauth", "emoji",
    "web", "challenge", "login", "dialog", "plugins", "tr", "policies", "ads",
    "business", "businesses", "hashtag", "photo", "photos", "media", "video",
    "videos", "notes", "checkin", "connect", "apps", "settings", "groups",
    "events", "watch", "marketplace", "pages", "people", "profile.php",
    "r.php", "l.php", "home", "index", "notifications", "messages", "friends",
}


def clean_handle(raw: str) -> str:
    handle = raw.strip().strip("/").rstrip(".,;:)").lower()
    if not handle or handle in RESERVED:
        return ""
    if handle.isdigit():
        return ""
    if len(handle) < 2 or len(handle) > 60:
        return ""
    return handle


def collect(html: str) -> tuple[str, str]:
    ig = fb = ""
    for m in IG_RE.finditer(html):
        ig = clean_handle(m.group(1))
        if ig:
            break
    for m in FB_RE.finditer(html):
        fb = clean_handle(m.group(1))
        if fb:
            break
    return ig, fb


def find_social(client: httpx.Client, base_url: str) -> tuple[str, str, str]:
    """Return (instagram, facebook, source_url) published on the site."""
    if not base_url.startswith("http"):
        base_url = "https://" + base_url
    parsed = urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    ig = fb = src = ""
    misses = 0
    for path in CONTACT_PATHS:
        url = root + path
        html = fetch_text(client, url)
        if not html:
            if path == "" and parsed.scheme == "https":
                html = fetch_text(client, "http://" + parsed.netloc + path)
            if not html:
                misses += 1
                if misses >= 2 and path in CONTACT_PATHS:
                    break
                continue
        misses = 0
        got_ig, got_fb = collect(html)
        if got_ig and not ig:
            ig, src = got_ig, url
        if got_fb and not fb:
            fb, src = got_fb, url
        if ig and fb:
            break
    return ig, fb, src


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Fill Instagram/Facebook handles published on company websites.")
    ap.add_argument("--csv", default=str(CSV_PATH), help="Prospect CSV to enrich")
    ap.add_argument("--websites", default=None,
                    help="CSV of company,website to use instead of the sheet")
    ap.add_argument("--country", action="append",
                    help="Only enrich rows in this country (repeatable)")
    ap.add_argument("--city", action="append",
                    help="Only enrich rows in this city (repeatable)")
    ap.add_argument("--limit", type=int, default=0, help="Max rows to enrich")
    ap.add_argument("--out", default=str(OUT_PATH),
                    help="Side CSV for all Instagram and Facebook handles")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    ap.add_argument("--delay", type=float, default=0.5,
                    help="Seconds between sites")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    header, rows = load_rows(csv_path)
    if header != HEADER:
        sys.exit(f"\n  Unexpected header: {header}\n  Expected: {HEADER}\n")
    websites = load_websites(Path(args.websites) if args.websites else None)

    todo = [r for r in rows if r[COL_WEBSITE].strip()
            or websites.get(r[COL_COMPANY].strip().lower())]
    if args.country:
        wanted = {c.lower() for c in args.country}
        todo = [r for r in todo if (r[COL_COUNTRY] or "").lower() in wanted]
    if args.city:
        wanted_cities = {c.lower() for c in args.city}
        todo = [r for r in todo if (r[COL_CITY] or "").lower() in wanted_cities]
    if args.limit:
        todo = todo[: args.limit]
    print(f"  {len(todo)} row(s) with a website; reading their socials ...",
          file=sys.stderr)

    side: list[list[str]] = []
    found_ig = 0
    with httpx.Client(headers=HEADERS, timeout=12) as client:
        for row in todo:
            company = row[COL_COMPANY].strip()
            site = (row[COL_WEBSITE].strip()
                    or websites.get(company.lower(), ""))
            ig, fb, src = find_social(client, site)
            if ig and not row[COL_INSTAGRAM].strip():
                row[COL_INSTAGRAM] = ig
                found_ig += 1
            if ig or fb:
                side.append([company, row[COL_COUNTRY], row[COL_CITY],
                             ig, fb, src])
                print(f"    {company:<34} -> ig={ig or '-':<22} fb={fb or '-'}")
            else:
                print(f"    {company:<34} -> (none found)", file=sys.stderr)
            time.sleep(args.delay)

    print(f"\n  Found {found_ig} new Instagram handle(s), "
          f"{len(side)} row(s) with a social link.", file=sys.stderr)
    if args.dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return
    if found_ig:
        write_csv(csv_path, header, rows)
        print(f"  Wrote {csv_path}", file=sys.stderr)
    if side:
        out = Path(args.out)
        write_csv(out, ["company", "country", "city", "instagram", "facebook",
                        "source"], side)
        print(f"  Wrote {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
