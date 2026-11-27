"""Discover independent jewellery businesses from OpenStreetMap.

Free, no API key. Queries Overpass for shops tagged jewelry/watch in the
target cities, keeps only those with real contact details (website, phone or
email), drops the big chains and any company already in the prospect CSV, and
writes a deduped CSV matching the Colour Diam sheet columns.

    .venv/bin/python scripts/discover_osm.py
    .venv/bin/python scripts/discover_osm.py --city "London" --limit 40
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
COL_PHONE = HEADER.index("contact number")

# City -> (country, south, west, north, east). Tight boxes around the trade
# districts so we get shops, not the whole metro.
CITIES: dict[str, tuple[str, float, float, float, float]] = {
    "Hong Kong": ("Hong Kong", 22.25, 114.13, 22.34, 114.22),
    "Singapore": ("Singapore", 1.26, 103.79, 1.33, 103.88),
    "London": ("United Kingdom", 51.49, -0.16, 51.54, -0.05),
    "Bangkok": ("Thailand", 13.72, 100.50, 13.76, 100.56),
    "Mumbai": ("India", 18.95, 72.81, 19.08, 72.90),
    "Dubai": ("United Arab Emirates", 25.20, 55.26, 25.29, 55.33),
    "New York": ("United States", 40.70, -74.05, 40.82, -73.93),
    "Los Angeles": ("United States", 33.95, -118.45, 34.15, -118.15),
    "Miami": ("United States", 25.70, -80.30, 25.90, -80.10),
    "Chicago": ("United States", 41.82, -87.72, 41.95, -87.58),
    "Dallas": ("United States", 32.70, -96.90, 32.85, -96.72),
    "Houston": ("United States", 29.68, -95.45, 29.83, -95.28),
    "Atlanta": ("United States", 33.68, -84.48, 33.82, -84.32),
    "San Francisco": ("United States", 37.72, -122.48, 37.82, -122.36),
    "Philadelphia": ("United States", 39.88, -75.24, 39.99, -75.10),
    "Boston": ("United States", 42.30, -71.12, 42.40, -71.00),
    "Seattle": ("United States", 47.54, -122.40, 47.66, -122.28),
    "Denver": ("United States", 39.68, -105.05, 39.80, -104.93),
    "Phoenix": ("United States", 33.38, -112.14, 33.52, -112.00),
    "San Diego": ("United States", 32.65, -117.22, 32.78, -117.10),
    "Washington DC": ("United States", 38.85, -77.10, 38.95, -76.96),
    "Detroit": ("United States", 42.28, -83.12, 42.40, -82.98),
    "Cleveland": ("United States", 41.44, -81.76, 41.55, -81.62),
    "Minneapolis": ("United States", 44.92, -93.34, 45.02, -93.20),
    "St. Louis": ("United States", 38.56, -90.28, 38.68, -90.14),
    "Las Vegas": ("United States", 36.05, -115.24, 36.18, -115.10),
    "Austin": ("United States", 30.20, -97.82, 30.32, -97.68),
    "Nashville": ("United States", 36.10, -86.86, 36.22, -86.72),
    "Charlotte": ("United States", 35.16, -80.92, 35.28, -80.78),
    "Portland": ("United States", 45.46, -122.76, 45.58, -122.62),
    "Honolulu": ("United States", 21.24, -157.92, 21.36, -157.78),
    "Paris": ("France", 48.86, 2.32, 48.88, 2.35),
    "Antwerp": ("Belgium", 51.21, 4.39, 51.23, 4.42),
    "Geneva": ("Switzerland", 46.19, 6.13, 46.21, 6.16),
    "Milan": ("Italy", 45.46, 9.17, 45.48, 9.21),
    "Tel Aviv": ("Israel", 32.05, 34.76, 32.09, 34.79),
    "Sydney": ("Australia", -33.88, 151.19, -33.85, 151.22),
    "Melbourne": ("Australia", -37.83, 144.95, -37.80, 144.98),
    "Toronto": ("Canada", 43.64, -79.40, 43.67, -79.37),
    "Los Angeles": ("United States", 34.04, -118.27, 34.08, -118.23),
    "Miami": ("United States", 25.76, -80.21, 25.79, -80.17),
    "Chicago": ("United States", 41.87, -87.65, 41.90, -87.61),
    "Kuala Lumpur": ("Malaysia", 3.13, 101.68, 3.17, 101.72),
    "Jakarta": ("Indonesia", -6.21, 106.80, -6.17, 106.84),
    "Manila": ("Philippines", 14.57, 120.97, 14.60, 121.01),
    "Tokyo": ("Japan", 35.66, 139.69, 35.69, 139.73),
    "Seoul": ("South Korea", 37.55, 126.97, 37.58, 127.01),
    "Taipei": ("Taiwan", 25.03, 121.51, 25.06, 121.55),
    "Macau": ("Macau", 22.18, 113.53, 22.21, 113.56),
    "Shenzhen": ("China", 22.53, 114.04, 22.56, 114.09),
    "Shanghai": ("China", 31.22, 121.46, 31.25, 121.50),
    "Ho Chi Minh City": ("Vietnam", 10.76, 106.68, 10.79, 106.72),
}

# Big chains and mass-market brands: not the independent-trade ICP.
CHAIN_PATTERNS = [
    "chow tai fook", "lukfook", "luk fook", "chow sang sang", "tsl",
    "周大福", "六福", "周生生", "謝瑞麟", "謝氏", "emperor", "英皇",
    "pandora", "swarovski", "cartier", "tiffany", "bulgari", "bvlgari",
    "van cleef", "chopard", "harry winston", "graff", "piaget", "chaumet",
    "boucheron", "dior", "chanel", "gucci", "hermes", "hermès", "louis vuitton",
    "rolex", "omega", "rado", "tissot", "longines", "tag heuer", "seiko",
    "citizen", "casio", "fossil", "daniel wellington", "garmin", "amplitude",
    "mabelle", "css", "gold trade-in", "收金", "當舖", "pawn",
    # Indian retail chains
    "tanishq", "bluestone", "caratlane", "zoya", "kalyan", "malabar",
    "joyalukkas", "joy alukkas", "pc jeweller", "senco", "khazana",
    "reliance jewels", "damas", "liali", "gitanjali",
    # International chains
    "h. stern", "h stern", "signet", "zales", "kay jewelers", "jared",
    "blue nile", "brilliant earth", "mejuri", "gorjana", "kendra scott",
    "al romaizan", "dhamani", "la putri", "mouawad",
]

# A shop must look like a jeweller (not a pure watch brand) to be kept.
JEWELLER_WORDS = [
    "jewel", "gem", "diamond", "gold", "goldsmith", "atelier", "珠寶", "珠",
    "金行", "鑽", "寶石", "首飾", "jewels", "jwlr",
]

# Names that are clearly not businesses (people, gifts shops, junk).
JUNK_WORDS = [
    "gifts center", "gift centre", "hussein", "eye candy", "jovial",
    "apprais", "engrav", "costume", "watch repair", "tattoo", "salon",
    "spa", "restaurant", "hotel", "casino", "trade-in", "cash for gold",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def overpass_query(bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    box = f"{s},{w},{n},{e}"
    return f"""
[out:json][timeout:90];
(
  node["shop"="jewelry"]({box});
  way["shop"="jewelry"]({box});
  node["shop"="watches"]({box});
  way["shop"="watches"]({box});
);
out center tags;
"""


MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
HEADERS = {"User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)"}


def fetch(bbox: tuple[float, float, float, float]) -> list[dict]:
    q = overpass_query(bbox)
    for url in MIRRORS:
        for attempt in range(2):
            try:
                r = httpx.post(url, data={"data": q}, headers=HEADERS, timeout=90)
                if r.status_code == 200:
                    return r.json().get("elements", [])
                print(f"    {url} -> HTTP {r.status_code}", file=sys.stderr)
            except Exception as e:  # noqa: BLE001 - network flakiness is expected
                print(f"    {url} -> {type(e).__name__}", file=sys.stderr)
            time.sleep(3)
    return []


def is_chain(name: str) -> bool:
    low = name.lower()
    return any(p in low for p in CHAIN_PATTERNS) or any(j in low for j in JUNK_WORDS)


def is_jeweller(name: str, tags: dict) -> bool:
    """Keep jewellery shops; drop pure watch dealers and unrelated brands."""
    if tags.get("shop") == "jewelry":
        return True
    low = name.lower()
    return any(w in low for w in JEWELLER_WORDS)


def too_similar(key: str, seen: set[str], threshold: float = 0.86) -> bool:
    """Catch near-duplicates like 'Mariane' vs 'Marianes'."""
    from difflib import SequenceMatcher
    for other in seen:
        if key == other:
            return True
        if abs(len(key) - len(other)) > 6:
            continue
        if SequenceMatcher(None, key, other).ratio() >= threshold:
            return True
    return False



def pick(tags: dict, *keys: str) -> str:
    for k in keys:
        v = tags.get(k)
        if v:
            return v.strip()
    return ""


def company_name(tags: dict) -> str:
    return pick(tags, "name:en", "name", "brand", "operator")


def address(tags: dict) -> str:
    parts = [
        pick(tags, "addr:housenumber"), pick(tags, "addr:street"),
        pick(tags, "addr:district", "addr:suburb"),
        pick(tags, "addr:city"),
    ]
    joined = ", ".join(p for p in parts if p)
    return joined or pick(tags, "address")


def website(tags: dict) -> str:
    return pick(tags, "website", "contact:website", "url")


def email(tags: dict) -> str:
    return pick(tags, "email", "contact:email")


def phone(tags: dict) -> str:
    return pick(tags, "phone", "contact:phone", "contact:mobile")


def instagram(tags: dict) -> str:
    ig = pick(tags, "contact:instagram", "instagram")
    if ig:
        return ig.lstrip("@").rstrip("/").split("/")[-1]
    url = website(tags)
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", url)
    return m.group(1) if m else ""


def normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


GENERIC_SUFFIXES = [
    "watchandjewelry", "watchandjewellery", "watchesandjewellery",
    "watchesandjewelry", "finejewelry", "finejewellery", "jewellery",
    "jewelry", "jewellers", "jewelers", "jeweller", "jeweler", "jewels",
    "jewel", "goldsmith", "companylimited", "limited", "ltd", "company",
    "and", "the", "co",
]


def core_name(name: str) -> str:
    """Strip generic trade words so 'Mariane Jewellery' ~ 'Mariane's Watch and Jewelry'."""
    key = normalise(name)
    changed = True
    while changed:
        changed = False
        for suffix in GENERIC_SUFFIXES:
            if key.endswith(suffix) and len(key) > len(suffix):
                key = key[: -len(suffix)]
                changed = True
    return key


def phone_key(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return digits[-8:] if len(digits) >= 8 else digits



def load_existing(path: Path) -> tuple[list[list[str]], set[str], set[str], set[str]]:
    if not path.is_file():
        return [], set(), set(), set()
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    names, emails, phones = set(), set(), set()
    for row in rows[1:]:
        if len(row) > COL_COMPANY and row[COL_COMPANY].strip():
            names.add(core_name(row[COL_COMPANY]))
        if len(row) > COL_EMAIL and row[COL_EMAIL].strip():
            emails.add(row[COL_EMAIL].strip().lower())
        if len(row) > COL_PHONE and row[COL_PHONE].strip():
            phones.add(phone_key(row[COL_PHONE]))
    return rows, names, emails, phones


def collect_city(city: str, country: str, bbox: tuple[float, float, float, float],
                 seen_names: set[str], seen_emails: set[str],
                 seen_phones: set[str], require_email: bool,
                 limit: int) -> list[list[str]]:
    """Return new, deduped rows for one city (does not touch the CSV)."""
    print(f"  {city}: querying OSM ...", file=sys.stderr)
    elements = fetch(bbox)
    print(f"    {len(elements)} raw elements", file=sys.stderr)
    rows: list[list[str]] = []
    for el in elements:
        tags = el.get("tags", {})
        name = company_name(tags)
        if not name or is_chain(name) or not is_jeweller(name, tags):
            continue
        em = email(tags)
        ph = phone(tags)
        web = website(tags)
        # Need at least one way to reach them.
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


def append_rows(csv_path: Path, rows: list[list[str]], next_no: int) -> int:
    """Append rows with sequential sr no; return the new next number."""
    write_header = not csv_path.is_file() or csv_path.stat().st_size == 0
    for row in rows:
        row[0] = str(next_no)
        next_no += 1
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(HEADER)
        w.writerows(rows)
    return next_no


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover independent jewellers from OSM.")
    ap.add_argument("--city", action="append", help="City to query (repeatable)")
    ap.add_argument("--limit", type=int, default=0, help="Max new rows to add")
    ap.add_argument("--require-email", action="store_true",
                    help="Only keep shops that publish an email")
    ap.add_argument("--csv", default=str(CSV_PATH), help="Prospect CSV to extend")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    args = ap.parse_args()

    cities = args.city or list(CITIES)
    unknown = [c for c in cities if c not in CITIES]
    if unknown:
        sys.exit(f"\n  Unknown city: {', '.join(unknown)}\n  Known: {', '.join(CITIES)}\n")

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1
    total = 0

    for city in cities:
        country, *bbox = CITIES[city]
        remaining = (args.limit - total) if args.limit else 0
        rows = collect_city(city, country, tuple(bbox), seen_names, seen_emails,
                            seen_phones, args.require_email, remaining)
        if not rows:
            print("    (nothing new)", file=sys.stderr)
            time.sleep(2)
            continue
        print(f"    +{len(rows)} new:")
        for row in rows:
            print(f"      {row[COL_COMPANY]:<34} {row[3]:<18} {row[COL_EMAIL] or row[COL_PHONE] or row[5]}")
        if not args.dry_run:
            next_no = append_rows(csv_path, rows, next_no)
        total += len(rows)
        if args.limit and total >= args.limit:
            break
        time.sleep(2)

    if total == 0:
        print("\n  No new prospects found.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {total} new prospect(s) (dry run; nothing written)")
    else:
        print(f"\n  Appended {total} new prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
