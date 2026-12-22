"""Discover jewellery businesses from Overture Maps (keyless open data).

Streams the public Overture ``place`` theme one Parquet part at a time,
keeps only jewellery / watch / diamond businesses that publish an email,
website or phone, dedupes against the prospect sheet, and appends rows in
the Colour Diam sheet format. Progress is tracked per part in
``data/overture_progress.txt`` so each run continues where the last stopped.

    python scripts/discover_overture.py --limit 120
    python scripts/discover_overture.py --dry-run --limit 20

Data licence: Overture Maps Foundation, per-theme (CDPA-Permissive-2.0).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
import urllib.request
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from discover_osm import (  # noqa: E402
    COL_COMPANY,
    COL_EMAIL,
    COL_PHONE,
    HEADER,
    append_rows,
    core_name,
    is_chain,
    load_existing,
    phone_key,
)

CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
PROGRESS_PATH = PROJECT_ROOT / "data" / "overture_progress.txt"

BASE = "https://overturemaps-us-west-2.s3.amazonaws.com/"
RELEASE = "2026-11-18.0"
PREFIX = f"release/{RELEASE}/theme=places/type=place/"

# Only keep categories that are actually jewellery / watch / diamond trades.
CATEGORY_SQL = (
    "(taxonomy.primary ILIKE '%jewel%' OR taxonomy.primary ILIKE '%watch%' "
    "OR taxonomy.primary ILIKE '%diamond%')"
)
CONTACT_SQL = (
    "(emails IS NOT NULL OR websites IS NOT NULL OR phones IS NOT NULL)"
)


def list_parts() -> list[str]:
    url = BASE + "?list-type=2&prefix=" + PREFIX + "&max-keys=1000"
    xml = urllib.request.urlopen(url, timeout=60).read().decode()
    keys = re.findall(r"<Key>([^<]+)</Key>", xml)
    return [BASE + k for k in keys if k.endswith(".parquet")]


def fetch_part(url: str, limit: int) -> list[dict]:
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    con.execute("SET threads=4; SET memory_limit='2GB';")
    q = f"""
    SELECT names.primary AS name, taxonomy.primary AS cat,
           array_to_string(emails, ';') AS emails,
           array_to_string(websites, ';') AS websites,
           array_to_string(phones, ';') AS phones,
           addresses[1].locality AS city,
           addresses[1].country AS country
    FROM read_parquet('{url}')
    WHERE {CATEGORY_SQL} AND {CONTACT_SQL}
    LIMIT {int(limit)}
    """
    cols = [d[0] for d in con.execute(q).description]
    return [dict(zip(cols, r)) for r in con.execute(q).fetchall()]


def first_email(raw: str) -> str:
    for e in re.split(r"[;,]", raw or ""):
        e = e.strip().lower()
        if re.match(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", e):
            return e
    return ""


def first_value(raw: str) -> str:
    for v in re.split(r"[;,]", raw or ""):
        v = v.strip()
        if v:
            return v
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Discover jewellers from Overture Maps.")
    ap.add_argument("--limit", type=int, default=120, help="Max new rows to add")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--progress", default=str(PROGRESS_PATH))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    progress_path = Path(args.progress)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1

    done: set[str] = set()
    if progress_path.is_file():
        done = {ln.strip() for ln in progress_path.read_text().splitlines() if ln.strip()}

    parts = list_parts()
    if not parts:
        print("  Overture list returned no parts; will retry next run.", file=sys.stderr)
        return 0

    added = 0
    for url in parts:
        if url in done:
            continue
        if args.limit and added >= args.limit:
            break
        try:
            rows = fetch_part(url, max(args.limit * 5, 500))
        except Exception as exc:  # noqa: BLE001
            print(f"  part failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            continue

        batch: list[list[str]] = []
        for r in rows:
            name = (r.get("name") or "").strip()
            if not name or is_chain(name):
                continue
            nm = core_name(name)
            if nm in seen_names:
                continue
            email = first_email(r.get("emails"))
            phone = first_value(r.get("phones"))
            phone_k = phone_key(phone) if phone else ""
            if email and email in seen_emails:
                continue
            if phone_k and phone_k in seen_phones:
                continue
            if not (email or phone or r.get("websites")):
                continue

            seen_names.add(nm)
            if email:
                seen_emails.add(email)
            if phone_k:
                seen_phones.add(phone_k)

            city = (r.get("city") or "").strip()
            country = (r.get("country") or "").strip()
            website = first_value(r.get("websites"))
            batch.append([
                "", "", name, country, city, city,
                email, phone, "", website,
            ])
            if args.limit and added + len(batch) >= args.limit:
                break

        if batch:
            if not args.dry_run:
                next_no = append_rows(csv_path, batch, next_no)
            added += len(batch)
            print(f"  +{len(batch)} from {url.split('/')[-1][:36]}", file=sys.stderr)
        if not args.dry_run:
            with progress_path.open("a", encoding="utf-8") as f:
                f.write(url + "\n")
        time.sleep(1)

    verb = "Would add" if args.dry_run else "Added"
    print(f"{verb} {added} prospect(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
