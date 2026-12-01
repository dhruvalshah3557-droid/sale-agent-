"""Build the Lab Grown dealer sheet from a curated seed of real lab-grown brands.

Lab-grown retailers sit behind Cloudflare (403 challenge pages), so scraping
their sites for a keyword is unreliable. The seed list in
data/labgrown_seed.csv is a hand-curated set of real, publicly known lab-grown
diamond retailers and jewellers, each with its real website. This script writes
them all to data/lab_grown_sheet.csv and, where a site is reachable, fills the
published contact email. It never invents an email: a blank means the site did
not expose one.

    .venv/bin/python scripts/verify_labgrown.py
    .venv/bin/python scripts/verify_labgrown.py --dry-run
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
SEED_CSV = PROJECT_ROOT / "data" / "labgrown_seed.csv"
OUT_CSV = PROJECT_ROOT / "data" / "lab_grown_sheet.csv"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram", "website"]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JUNK_EMAIL = re.compile(
    r"(example\.|sentry|wixpress|@2x|\.png$|\.jpg$|\.jpeg$|\.gif$|\.webp$|"
    r"\.svg$|\.css$|\.js$|domain\.com|email\.com$|yourdomain|sentry\.io|"
    r"@sentry|@wix|u003e)",
    re.I,
)
CONTACT_PATHS = ["", "/contact", "/contact-us"]
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}


def fetch_text(client: httpx.Client, url: str) -> str:
    try:
        r = client.get(url, follow_redirects=True,
                       timeout=httpx.Timeout(8.0, connect=5.0))
        if r.status_code < 400 and "text/html" in r.headers.get("content-type", ""):
            return r.text
    except Exception:  # noqa: BLE001 - dead domains are expected
        return ""
    return ""


def find_email(client: httpx.Client, base_url: str) -> str:
    root = base_url.rstrip("/")
    for path in CONTACT_PATHS:
        html = fetch_text(client, root + path)
        if not html:
            continue
        for m in re.finditer(r'mailto:([^"\'?>\s]+)', html, re.I):
            cand = m.group(1).strip()
            if EMAIL_RE.fullmatch(cand) and not JUNK_EMAIL.search(cand):
                return cand.lower()
        for m in EMAIL_RE.finditer(html):
            cand = m.group(0)
            if not JUNK_EMAIL.search(cand):
                return cand.lower()
    return ""


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the lab-grown dealer sheet.")
    ap.add_argument("--seed", default=str(SEED_CSV))
    ap.add_argument("--out", default=str(OUT_CSV))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--delay", type=float, default=0.4)
    args = ap.parse_args()

    seed = Path(args.seed)
    if not seed.is_file():
        sys.exit(f"\n  No such seed file: {seed}\n")
    with seed.open(newline="", encoding="utf-8") as f:
        seeds = list(csv.DictReader(f))
    print(f"  {len(seeds)} lab-grown brand(s) in the seed ...", file=sys.stderr)

    rows: list[list[str]] = []
    out = Path(args.out)
    with httpx.Client(headers=HEADERS) as client:
        for s in seeds:
            company = (s.get("company name") or "").strip()
            site = (s.get("website") or "").strip()
            if not company or not site:
                continue
            try:
                email = find_email(client, site)
            except Exception:  # noqa: BLE001 - one bad site must not stop the run
                email = ""
            rows.append(["", "", company, (s.get("country") or "").strip(),
                         (s.get("city") or "").strip(), "", email, "",
                         "", site])
            print(f"    {company:<28} {email or '(no public email)'}", flush=True)
            if not args.dry_run:
                _write(out, rows)
            time.sleep(args.delay)

    print(f"\n  {len(rows)} lab-grown dealer(s).", file=sys.stderr)
    if args.dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return
    print(f"  Wrote {len(rows)} row(s) to {out}", file=sys.stderr)


def _write(out: Path, rows: list[list[str]]) -> None:
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for i, row in enumerate(rows, start=1):
            row[0] = str(i)
            w.writerow(row)


if __name__ == "__main__":
    main()
