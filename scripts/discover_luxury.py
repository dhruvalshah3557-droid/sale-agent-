"""Discover luxury channel partners from OpenStreetMap.

People who spend $100,000+ on cars and houses are not in any lawful public
dataset of private individuals. The legitimate, trade-first route is the
businesses that already serve them: luxury car dealerships and prime real
estate agencies. A referral or partnership through them reaches the same
buyers, and every row here is a real business with a published contact.

This queries OSM for car dealers and estate agents in the target cities and
keeps only names that match the luxury/prime segment, so the sheet stays on
topic. It is a channel list, not a list of private buyers.

    .venv/bin/python scripts/discover_luxury.py --country "United Arab Emirates"
    .venv/bin/python scripts/discover_luxury.py --city "Dubai" --dry-run

Writes data/luxury_channel_sheet.csv with the same columns as the trade sheet.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

from discover_osm import (
    CITIES,
    HEADER,
    append_rows,
    address,
    company_name,
    core_name,
    email,
    instagram,
    load_existing,
    phone,
    phone_key,
    too_similar,
    website,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "luxury_channel_sheet.csv"
PROGRESS_PATH = PROJECT_ROOT / "data" / "discover_luxury_progress.txt"

MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
HEADERS = {"User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)"}

CHANNEL_FILTERS = """
  node["shop"="car"]({box});
  way["shop"="car"]({box});
  node["shop"="caravan"]({box});
  way["shop"="caravan"]({box});
  node["office"="estate_agent"]({box});
  way["office"="estate_agent"]({box});
  node["shop"="estate_agent"]({box});
  way["shop"="estate_agent"]({box});
"""

# Names/tags that signal the luxury / prime segment.
LUXURY_WORDS = [
    "ferrari", "lamborghini", "porsche", "bentley", "rolls-royce", "rolls royce",
    "aston martin", "mclaren", "maserati", "bugatti", "morgan", "lotus",
    "audi", "mercedes", "bmw", "lexus", "jaguar", "land rover", "range rover",
    "prestige", "luxury", "supercar", "exotic", "performance",
    "prime", "sotheby", "knight frank", "christie", "savills",
    "chestertons", "luxury property", "luxury real estate", "fine homes",
    "private office", "penthouse", "waterfront", "exclusive", "realty",
]
# Junk / unrelated.
EXCLUDE = [
    "parts", "tyre", "tire", "repair", "garage", "wash", "rental", "hire",
    "insurance", "scrap", "used car", "budget", "cheap", "pawn",
    "school", "auto sales", "aa motors", "china motors", "car pros",
]


def overpass_query(bbox):
    s, w, n, e = bbox
    box = f"{s},{w},{n},{e}"
    return f"[out:json][timeout:90];\n(\n{CHANNEL_FILTERS.format(box=box)}\n);\nout center tags;\n"


def fetch(bbox):
    q = overpass_query(bbox)
    for url in MIRRORS:
        for _ in range(2):
            try:
                r = httpx.post(url, data={"data": q}, headers=HEADERS, timeout=90)
                if r.status_code == 200:
                    return r.json().get("elements", [])
                print(f"    {url} -> HTTP {r.status_code}", file=sys.stderr)
            except Exception as e:  # noqa: BLE001
                print(f"    {url} -> {type(e).__name__}", file=sys.stderr)
            time.sleep(3)
    return None


def is_luxury(name, tags):
    low = name.lower()
    if any(x in low for x in EXCLUDE):
        return False
    hay = low + " " + " ".join(
        str(v).lower() for v in tags.values() if isinstance(v, str))
    return any(w in hay for w in LUXURY_WORDS)


def collect_city(city, country, bbox, seen_names, seen_emails, seen_phones,
                 require_email, limit):
    print(f"  {city}: querying OSM ...", file=sys.stderr)
    elements = fetch(bbox)
    if elements is None:
        print("    (all mirrors failed; will retry next run)", file=sys.stderr)
        return None
    print(f"    {len(elements)} raw elements", file=sys.stderr)
    rows = []
    for el in elements:
        tags = el.get("tags", {})
        name = company_name(tags)
        if not name or not is_luxury(name, tags):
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
    ap = argparse.ArgumentParser(description="Discover luxury car and estate channel partners.")
    ap.add_argument("--city", action="append")
    ap.add_argument("--country", action="append")
    ap.add_argument("--limit", type=int, default=0)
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
        rows = collect_city(city, country, tuple(bbox), seen_names, seen_emails,
                            seen_phones, args.require_email, remaining)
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
        print("\n  No new luxury channel partners found.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {total} new (dry run; nothing written)")
    else:
        print(f"\n  Appended {total} new luxury channel partner(s) to {csv_path}")


if __name__ == "__main__":
    main()
