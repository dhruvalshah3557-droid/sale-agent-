"""Discover jewellery and gem businesses from Wikidata.

Trade list only: companies that Wikidata publishes with a website, email or
phone. No private individuals.

    .venv/bin/python scripts/discover_wikidata.py
    .venv/bin/python scripts/discover_wikidata.py --limit 80 --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import unquote

import httpx

from discover_osm import (
    CSV_PATH,
    HEADER,
    append_rows,
    core_name,
    is_chain,
    load_existing,
    phone_key,
    too_similar,
)

SPARQL = "https://query.wikidata.org/sparql"
HEADERS = {
    "User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)",
    "Accept": "application/sparql-results+json",
}

# Jewellery / gem / diamond businesses with a published contact.
QUERY = """
SELECT DISTINCT ?item ?itemLabel ?website ?email ?phone ?countryLabel ?cityLabel WHERE {
  ?item wdt:P452 wd:Q161219.
  OPTIONAL { ?item wdt:P856 ?website }
  OPTIONAL { ?item wdt:P968 ?email }
  OPTIONAL { ?item wdt:P1329 ?phone }
  OPTIONAL { ?item wdt:P17 ?country }
  OPTIONAL { ?item wdt:P131 ?city }
  FILTER(BOUND(?website) || BOUND(?email) || BOUND(?phone))
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
LIMIT 250
"""


def _val(row: dict, key: str) -> str:
    v = (row.get(key) or {}).get("value") or ""
    return unquote(v).strip()


def fetch_rows(client: httpx.Client) -> list[dict]:
    r = client.post(SPARQL, data={"query": QUERY}, headers=HEADERS, timeout=90)
    r.raise_for_status()
    return r.json().get("results", {}).get("bindings", [])


def main() -> None:
    ap = argparse.ArgumentParser(description="Import jewellery firms from Wikidata.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1

    print("  querying Wikidata ...", file=sys.stderr)
    with httpx.Client() as client:
        try:
            bindings = fetch_rows(client)
        except Exception as e:  # noqa: BLE001
            sys.exit(f"  Wikidata failed: {type(e).__name__}: {e}")
    print(f"  {len(bindings)} raw rows", file=sys.stderr)

    rows: list[list[str]] = []
    for b in bindings:
        name = _val(b, "itemLabel")
        if not name or name.startswith("Q") or is_chain(name):
            continue
        key = core_name(name)
        if too_similar(key, seen_names):
            continue
        website = _val(b, "website")
        email = _val(b, "email").replace("mailto:", "").lower()
        phone = _val(b, "phone")
        if not (website or email or phone):
            continue
        pk = phone_key(phone) if phone else ""
        if (email and email in seen_emails) or (pk and pk in seen_phones):
            continue
        seen_names.add(key)
        if email:
            seen_emails.add(email)
        if pk:
            seen_phones.add(pk)
        country = _val(b, "countryLabel")
        city = _val(b, "cityLabel")
        rows.append(["", "", name, country, city, "", email, phone, "", website])
        print(f"    {name:<40} {country:<18} {email or phone or website}")
        if args.limit and len(rows) >= args.limit:
            break

    if not rows:
        print("\n  No new Wikidata prospects.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {len(rows)} new (dry run; nothing written)")
        return
    append_rows(csv_path, rows, next_no)
    print(f"\n  Appended {len(rows)} new Wikidata prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
