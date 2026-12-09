"""Discover jewellery businesses across the Philippines via OSM Nominatim.

Philippine jewellers are sparsely tagged in OpenStreetMap and most publish no
email or website at all, so this sweeps many cities with two queries each
(the shop-tag filter and a free-text name search), keeps only businesses that
name-contact them, drops chains and duplicates, and appends them to the
prospect sheet. Contact (website, phone or email) is required; nothing is
invented.

    .venv/bin/python scripts/discover_ph.py --dry-run
    .venv/bin/python scripts/discover_ph.py --limit 80
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

from discover_osm import (
    CSV_PATH,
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
COUNTRY = "Philippines"

CITIES = [
    "Manila", "Quezon City", "Makati", "Pasig", "Taguig", "Mandaluyong",
    "San Juan", "Caloocan", "Paranaque", "Las Pinas", "Muntinlupa", "Marikina",
    "Valenzuela", "Malabon", "Navotas", "Pateros", "Antipolo", "Cainta",
    "Cebu City", "Mandaue", "Lapu-Lapu", "Talisay Cebu", "Davao City", "Tagum",
    "Iloilo City", "Bacolod", "Cagayan de Oro", "Baguio", "Angeles City",
    "Dagupan", "Urdaneta", "Batangas City", "Lipa", "Lucena", "Naga City",
    "Legazpi", "General Santos", "Zamboanga City", "Butuan", "Iligan",
    "Olongapo", "Dumaguete", "Tacloban", "Ormoc", "Roxas City",
    "Puerto Princesa", "Tarlac City", "Surigao City", "Cotabato City",
    "San Fernando Pampanga",
]


def search(client: httpx.Client, q: str) -> list[dict]:
    r = client.get(
        NOMINATIM,
        params={"q": q, "format": "jsonv2", "limit": 50, "addressdetails": 1,
                "extratags": 1, "namedetails": 1, "dedupe": 1},
        headers=HEADERS, timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []


def contacts(extra: dict) -> tuple[str, str, str, str]:
    email = (extra.get("email") or extra.get("contact:email") or "").strip()
    phone = (extra.get("phone") or extra.get("contact:phone")
             or extra.get("contact:mobile") or extra.get("mobile") or "").strip()
    web = (extra.get("website") or extra.get("contact:website")
           or extra.get("url") or "").strip()
    ig = (extra.get("contact:instagram") or "").lstrip("@").strip()
    return email, phone, web, ig


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover PH jewellers via Nominatim.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--delay", type=float, default=1.3)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1
    rows: list[list[str]] = []

    with httpx.Client() as client:
        for city in CITIES:
            for query in (f"[shop=jewelry] {city}", f"jewelry {city} Philippines"):
                try:
                    hits = search(client, query)
                except Exception as e:  # noqa: BLE001
                    print(f"  {query}: {type(e).__name__}", file=sys.stderr)
                    time.sleep(args.delay)
                    continue
                time.sleep(args.delay)
                for hit in hits:
                    name = (hit.get("name") or "").strip()
                    extra = dict(hit.get("extratags") or {})
                    tags = dict(extra)
                    if hit.get("type"):
                        tags.setdefault("shop", hit.get("type"))
                    if not name or is_chain(name) or not is_jeweller(name, tags):
                        continue
                    email, phone, web, ig = contacts(extra)
                    if not (email or phone or web):
                        continue
                    key = core_name(name)
                    if too_similar(key, seen_names):
                        continue
                    pk = phone_key(phone) if phone else ""
                    if (email and email.lower() in seen_emails) or (pk and pk in seen_phones):
                        continue
                    addr = hit.get("display_name") or ""
                    seen_names.add(key)
                    if email:
                        seen_emails.add(email.lower())
                    if pk:
                        seen_phones.add(pk)
                    rows.append(["", "", name, COUNTRY, city, addr, email, phone, ig, web])
                    print(f"  {name:<38} {city:<18} {email or phone or web}")
                    if args.limit and len(rows) >= args.limit:
                        break
                if args.limit and len(rows) >= args.limit:
                    break
            if args.limit and len(rows) >= args.limit:
                break

    if not rows:
        print("\n  No new Philippine prospects found.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {len(rows)} new (dry run; nothing written)")
        return
    append_rows(csv_path, rows, next_no)
    print(f"\n  Appended {len(rows)} new Philippine prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
