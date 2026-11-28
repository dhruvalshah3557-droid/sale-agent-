"""Build a lab-grown diamond dealer sheet from real prospect websites.

OpenStreetMap has no "lab-grown" tag, and a shop's name rarely says it, so the
only honest way to know a dealer sells lab-grown stones is to read what they
publish. This walks the trade prospect list, fetches each company's website
(the recorded URL, or a guessed domain only when --guess is set), and keeps
the company when the page mentions lab-grown / created / cultured / synthetic
diamonds, moissanite, or a known lab-grown brand.

    .venv/bin/python scripts/find_labgrown.py --limit 100
    .venv/bin/python scripts/find_labgrown.py --dry-run

Writes data/lab_grown_sheet.csv with the same columns as the trade sheet, so
scripts/sheet_sync.py can push it to a "Lab Grown" tab. Nothing is invented:
a row only appears when the site actually says lab-grown.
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
SRC_CSV = PROJECT_ROOT / "data" / "prospects_sheet.csv"
OUT_CSV = PROJECT_ROOT / "data" / "lab_grown_sheet.csv"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram", "website"]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_WEBSITE = HEADER.index("website")

# Phrases that mean the site really sells lab-grown stones.
LABGROWN_RE = re.compile(
    r"(lab[\s\-]?grown|lab[\s\-]?created|lab[\s\-]?grown\s+diamond|"
    r"created\s+diamond|cultured\s+diamond|synthetic\s+diamond|"
    r"moissanite|diamond\s+foundry|clean\s+origin|brilliant\s+earth|"
    r"lightbox\s+jewelry|vrai\b|lgd\b)",
    re.I,
)
CONTACT_PATHS = ["", "/lab-grown", "/lab-grown-diamonds", "/about",
                 "/about-us", "/pages/about", "/collections/all"]
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}


def slug_candidates(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]", "", name.lower())
    words = [w for w in base.split() if w not in {
        "the", "and", "of", "co", "ltd", "limited", "inc", "llc", "corp",
        "company", "jewellery", "jewelry", "jewellers", "jewelers", "jewels",
        "fine", "goldsmith", "atelier", "boutique"}]
    if not words:
        return []
    joined = "".join(words)
    hyph = "-".join(words)
    tlds = [".com", ".co.uk", ".com.hk", ".com.sg", ".co", ".ae", ".in",
            ".de", ".fr", ".it", ".es", ".com.au", ".ca"]
    out = []
    for tld in tlds:
        out.append(f"https://{joined}{tld}")
        if hyph != joined:
            out.append(f"https://{hyph}{tld}")
    return out


def fetch_text(client: httpx.Client, url: str) -> str:
    try:
        r = client.get(url, follow_redirects=True, timeout=12)
        # Some sites return 403 to bots but still send the page body; keep it.
        if r.status_code < 400 and "text/html" in r.headers.get("content-type", ""):
            return r.text
        if r.status_code == 403 and len(r.text) > 2000:
            return r.text
    except Exception:  # noqa: BLE001 - dead domains are expected
        return ""
    return ""


def is_labgrown_site(client: httpx.Client, base_url: str) -> bool:
    root = base_url.rstrip("/")
    for path in CONTACT_PATHS:
        html = fetch_text(client, root + path)
        if html and LABGROWN_RE.search(html):
            return True
    return False


def load_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def load_existing(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    with path.open(newline="", encoding="utf-8") as f:
        return {(row[COL_COMPANY] or "").strip().lower()
                for row in csv.reader(f) if len(row) > COL_COMPANY}


def main() -> None:
    ap = argparse.ArgumentParser(description="Find lab-grown dealers from websites.")
    ap.add_argument("--csv", default=str(SRC_CSV), help="Trade prospect CSV")
    ap.add_argument("--out", default=str(OUT_CSV), help="Lab-grown output CSV")
    ap.add_argument("--limit", type=int, default=0, help="Max sites to check")
    ap.add_argument("--guess", action="store_true",
                    help="Guess domains when no website is on file (risky)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--delay", type=float, default=0.4, help="Seconds between sites")
    args = ap.parse_args()

    src = Path(args.csv)
    if not src.is_file():
        sys.exit(f"\n  No such CSV: {src}\n")
    header, rows = load_rows(src)
    if header != HEADER:
        sys.exit(f"\n  Unexpected header: {header}\n")
    out_path = Path(args.out)
    already = load_existing(out_path)

    todo = [r for r in rows if r[COL_COMPANY].strip()]
    # Websites on file first; those are the ones we can check without guessing.
    todo.sort(key=lambda r: 0 if r[COL_WEBSITE].strip() else 1)
    if args.limit:
        todo = todo[: args.limit]
    print(f"  {len(todo)} site(s) to check ...", file=sys.stderr)

    matches: list[list[str]] = []
    with httpx.Client(headers=HEADERS) as client:
        for row in todo:
            company = row[COL_COMPANY].strip()
            if company.lower() in already:
                continue
            site = row[COL_WEBSITE].strip()
            if site:
                candidates = [site]
            elif args.guess:
                candidates = slug_candidates(company)
            else:
                print(f"    {company:<34} -> (no website on file)", file=sys.stderr)
                continue
            hit = False
            for url in candidates[:6]:
                if not url.startswith("http"):
                    url = "https://" + url
                if is_labgrown_site(client, url):
                    hit = True
                    break
            if hit:
                matches.append(list(row))
                print(f"    {company:<34} -> LAB-GROWN")
            else:
                print(f"    {company:<34} -> (no)", file=sys.stderr)
            time.sleep(args.delay)

    print(f"\n  {len(matches)} lab-grown dealer(s) found.", file=sys.stderr)
    if args.dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return
    if not matches:
        return
    write_header = not out_path.is_file() or out_path.stat().st_size == 0
    next_no = 1
    if not write_header:
        with out_path.open(newline="", encoding="utf-8") as f:
            next_no = sum(1 for _ in f)
    with out_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(HEADER)
        for row in matches:
            row[0] = str(next_no)
            next_no += 1
            w.writerow(row)
    print(f"  Appended {len(matches)} row(s) to {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
