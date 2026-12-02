"""Discover jewellery shops via OSM Nominatim (no Overpass).

Searches published shop names in USA / Hong Kong / Bangkok, then keeps only
rows with a website, phone or email. Trade list, not private people.

    .venv/bin/python scripts/discover_nominatim.py
    .venv/bin/python scripts/discover_nominatim.py --limit 80 --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

from discover_osm import (
    CSV_PATH,
    HEADER,
    append_rows,
    core_name,
    is_chain,
    is_jeweller,
    load_existing,
    phone_key,
    too_similar,
)

NOMINATIM = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)"}

SEARCHES = [
    ("New York", "United States", "New York"),
    ("Manhattan", "United States", "New York"),
    ("Brooklyn", "United States", "Brooklyn"),
    ("Los Angeles", "United States", "Los Angeles"),
    ("Beverly Hills", "United States", "Beverly Hills"),
    ("Miami", "United States", "Miami"),
    ("Miami Beach", "United States", "Miami Beach"),
    ("Scottsdale", "United States", "Scottsdale"),
    ("Houston", "United States", "Houston"),
    ("Dallas", "United States", "Dallas"),
    ("Chicago", "United States", "Chicago"),
    ("Boston", "United States", "Boston"),
    ("San Francisco", "United States", "San Francisco"),
    ("Las Vegas", "United States", "Las Vegas"),
    ("Honolulu", "United States", "Honolulu"),
    ("Palm Beach", "United States", "Palm Beach"),
    ("Tsim Sha Tsui", "Hong Kong", "Tsim Sha Tsui"),
    ("Central Hong Kong", "Hong Kong", "Central Hong Kong"),
    ("Hung Hom", "Hong Kong", "Hung Hom"),
    ("Causeway Bay", "Hong Kong", "Causeway Bay"),
    ("Mong Kok", "Hong Kong", "Mong Kok"),
    ("Jordan Hong Kong", "Hong Kong", "Jordan"),
    ("Wan Chai", "Hong Kong", "Wan Chai"),
    ("Kowloon", "Hong Kong", "Kowloon"),
    ("Bangkok", "Thailand", "Bangkok"),
    ("Silom Bangkok", "Thailand", "Bangkok"),
    ("Charoen Krung", "Thailand", "Bangkok"),
    ("Chiang Mai", "Thailand", "Chiang Mai"),
    ("Phuket", "Thailand", "Phuket"),
]


def search(client: httpx.Client, q: str) -> list[dict]:
    r = client.get(
        NOMINATIM,
        params={
            "q": f"[shop=jewelry] {q}",
            "format": "jsonv2",
            "limit": 50,
            "addressdetails": 1,
            "extratags": 1,
            "namedetails": 1,
            "dedupe": 1,
        },
        headers=HEADERS,
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []


def lookup(client: httpx.Client, osm_type: str, osm_id: int) -> dict:
    prefix = {"node": "N", "way": "W", "relation": "R"}.get(osm_type, "")
    if not prefix or not osm_id:
        return {}
    r = client.get(
        "https://nominatim.openstreetmap.org/lookup",
        params={
            "osm_ids": f"{prefix}{osm_id}",
            "format": "json",
            "extratags": 1,
            "addressdetails": 1,
        },
        headers=HEADERS,
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    return data[0] if isinstance(data, list) and data else {}


def main() -> None:
    ap = argparse.ArgumentParser(description="Nominatim jewellery shop search.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--delay", type=float, default=1.2)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1
    rows: list[list[str]] = []

    with httpx.Client() as client:
        for q, country, city_fallback in SEARCHES:
            print(f"  {q} ...", file=sys.stderr)
            try:
                hits = search(client, q)
            except Exception as e:  # noqa: BLE001
                print(f"    {type(e).__name__}", file=sys.stderr)
                time.sleep(args.delay)
                continue
            print(f"    {len(hits)} hits", file=sys.stderr)
            for hit in hits:
                name = (hit.get("name") or "").strip()
                extra = dict(hit.get("extratags") or {})
                tags = dict(extra)
                if hit.get("type"):
                    tags.setdefault("shop", hit.get("type"))
                if not name or is_chain(name) or not is_jeweller(name, tags):
                    continue
                key = core_name(name)
                if too_similar(key, seen_names):
                    continue
                email = (extra.get("email") or extra.get("contact:email") or "").strip()
                phone = (extra.get("phone") or extra.get("contact:phone") or "").strip()
                web = (extra.get("website") or extra.get("contact:website")
                       or extra.get("url") or "").strip()
                if not (email or phone or web):
                    try:
                        detail = lookup(client, hit.get("osm_type") or "",
                                        int(hit.get("osm_id") or 0))
                    except Exception:
                        detail = {}
                    extra.update(detail.get("extratags") or {})
                    email = (extra.get("email") or extra.get("contact:email") or "").strip()
                    phone = (extra.get("phone") or extra.get("contact:phone") or "").strip()
                    web = (extra.get("website") or extra.get("contact:website")
                           or extra.get("url") or "").strip()
                    time.sleep(args.delay)
                if not (email or phone or web):
                    continue
                pk = phone_key(phone) if phone else ""
                if (email and email.lower() in seen_emails) or (pk and pk in seen_phones):
                    continue
                addr = hit.get("display_name") or ""
                city = ((hit.get("address") or {}).get("city")
                        or (hit.get("address") or {}).get("suburb")
                        or city_fallback)
                ig = (extra.get("contact:instagram") or "").lstrip("@")
                seen_names.add(key)
                if email:
                    seen_emails.add(email.lower())
                if pk:
                    seen_phones.add(pk)
                rows.append(["", "", name, country, city, addr, email, phone, ig, web])
                print(f"    {name:<34} {city:<18} {email or phone or web}")
                if args.limit and len(rows) >= args.limit:
                    break
            if args.limit and len(rows) >= args.limit:
                break
            time.sleep(args.delay)

    if not rows:
        print("\n  No new Nominatim prospects.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {len(rows)} new (dry run; nothing written)")
        return
    append_rows(csv_path, rows, next_no)
    print(f"\n  Appended {len(rows)} new Nominatim prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
