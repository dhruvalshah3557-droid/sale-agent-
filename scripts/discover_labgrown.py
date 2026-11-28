"""Discover lab-grown diamond and jewellery dealers from OpenStreetMap.

OpenStreetMap has no "lab-grown" tag, so this queries every jewellery shop in
the target cities and keeps only the ones whose name says they sell lab-grown
or created stones (lab grown, lab-grown, labgrown, created, cultured,
synthetic, moissanite). Everything else is dropped, so the sheet stays
lab-grown-only.

    .venv/bin/python scripts/discover_labgrown.py --country "United States"
    .venv/bin/python scripts/discover_labgrown.py --city "New York" --dry-run

Writes data/lab_grown_sheet.csv with the same columns as the trade sheet.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

from discover_osm import (
    CITIES,
    HEADER,
    append_rows,
    collect_city,
    load_existing,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "lab_grown_sheet.csv"
PROGRESS_PATH = PROJECT_ROOT / "data" / "discover_labgrown_progress.txt"

# A name must contain one of these to count as a lab-grown dealer.
LABGROWN_PATTERNS = [
    "lab grown", "lab-grown", "labgrown", "lab created", "lab-created",
    "labcreated", "created diamond", "created diamonds", "cultured diamond",
    "cultured diamonds", "synthetic diamond", "synthetic diamonds",
    "moissanite", "lgd", "green rocks", "diamond foundry", "clean origin",
    "vrai", "brilliant earth", "lightbox", "pandora lab",
]


def is_labgrown(name: str, tags: dict) -> bool:
    low = name.lower()
    return any(p in low for p in LABGROWN_PATTERNS)


def collect_labgrown_city(city, country, bbox, seen_names, seen_emails,
                          seen_phones, require_email, limit):
    """Like collect_city, but keep only lab-grown dealers."""
    print(f"  {city}: querying OSM ...", file=sys.stderr)
    from discover_osm import (
        COL_COMPANY, COL_EMAIL, COL_PHONE, address, company_name, email,
        fetch, instagram, is_chain, is_jeweller, phone_key, core_name,
        too_similar, website,
    )
    elements = fetch(bbox)
    if elements is None:
        print("    (all mirrors failed; will retry next run)", file=sys.stderr)
        return None
    print(f"    {len(elements)} raw elements", file=sys.stderr)
    rows = []
    for el in elements:
        tags = el.get("tags", {})
        name = company_name(tags)
        if not name or is_chain(name) or not is_jeweller(name, tags):
            continue
        if not is_labgrown(name, tags):
            continue
        em = email(tags)
        ph = phone(tags)
        web = website(tags)
        if not (em or ph or web):
            continue
        if require_email and not em:
            continue
        key = core_name(name)
        pk = phone_key(ph) if ph else ""
        if (too_similar(key, seen_names)
                or (em and em.lower() in seen_emails)
                or (pk and pk in seen_phones)):
            continue
        seen_names.add(key)
        if em:
            seen_emails.add(em.lower())
        if pk:
            seen_phones.add(pk)
        rows.append(["", "", name, country, city, address(tags), em, ph,
                     instagram(tags), web])
        if limit and len(rows) >= limit:
            break
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover lab-grown diamond dealers.")
    ap.add_argument("--city", action="append", help="City to query (repeatable)")
    ap.add_argument("--country", action="append", help="Only this country")
    ap.add_argument("--limit", type=int, default=0, help="Max new rows to add")
    ap.add_argument("--require-email", action="store_true")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--progress", default=str(PROGRESS_PATH))
    ap.add_argument("--reset-progress", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.reset_progress and Path(args.progress).exists():
        Path(args.progress).unlink()

    if args.city:
        cities = args.city
    elif args.country:
        wanted = {c.lower() for c in args.country}
        cities = [c for c, v in CITIES.items() if v[0].lower() in wanted]
    else:
        cities = list(CITIES)
    unknown = [c for c in cities if c not in CITIES]
    if unknown:
        sys.exit(f"\n  Unknown city: {', '.join(unknown)}\n")

    progress_path = Path(args.progress)
    if progress_path.is_file() and not args.city:
        done = {line.strip() for line in progress_path.read_text().splitlines()}
        cities = [c for c in cities if c not in done]
        if done:
            print(f"  Resuming: {len(done)} cities done, {len(cities)} left.",
                  file=sys.stderr)

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1
    total = 0

    for city in cities:
        country, *bbox = CITIES[city]
        remaining = (args.limit - total) if args.limit else 0
        rows = collect_labgrown_city(city, country, tuple(bbox), seen_names,
                                     seen_emails, seen_phones,
                                     args.require_email, remaining)
        if rows is None:
            continue
        if rows:
            print(f"    +{len(rows)} new:")
            for row in rows:
                print(f"      {row[2]:<34} {row[3]:<18} {row[6] or row[7] or row[5]}")
            if not args.dry_run:
                next_no = append_rows(csv_path, rows, next_no)
            total += len(rows)
        else:
            print("    (nothing new)", file=sys.stderr)
        if not args.dry_run:
            with progress_path.open("a", encoding="utf-8") as f:
                f.write(city + "\n")
        if args.limit and total >= args.limit:
            break
        time.sleep(2)

    if total == 0:
        print("\n  No new lab-grown dealers found.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {total} new (dry run; nothing written)")
    else:
        print(f"\n  Appended {total} new lab-grown dealer(s) to {csv_path}")


if __name__ == "__main__":
    main()
