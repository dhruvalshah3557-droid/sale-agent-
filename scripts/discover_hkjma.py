"""Import published Hong Kong jewellery-manufacturer contacts from HKJMA.

The Hong Kong Jewelry Manufacturers' Association publishes a public member
directory with company name, email, phone, website and address. That is a
trade list, not private individuals.

    .venv/bin/python scripts/discover_hkjma.py
    .venv/bin/python scripts/discover_hkjma.py --limit 40 --dry-run
"""

from __future__ import annotations

import argparse
import html as html_lib
import re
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
    load_existing,
    phone_key,
    too_similar,
)

LIST_URL = "https://www.jewelry.org.hk/en/membership/our-member.php"
DETAIL_URL = "https://www.jewelry.org.hk/en/membership/our-member-details.php"
HEADERS = {
    "User-Agent": "ColourDiam-prospect-research/1.0 (sales@colourdiam.com)",
    "Accept-Language": "en-US,en;q=0.9",
}

SKIP_WORDS = [
    "bank of china", "hang seng", "airwallex", "brink", "loomis",
    "ups capital", "epicor", "eastop computer", "soft technology",
    "nova insurance", "anglo east surety", "objective management",
    "informa markets", "metter-toledo", "mettler", "securall",
    "union laser", "chow tai fook", "chow sang sang", "luk fook",
    "tsl jewellery", "lao feng xiang",     "cvd diamond", "azure risk", "hang seng bank",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
MEMBER_RE = re.compile(
    r'our-member-details\.php\?member_id=(\d+)">([^<]+)</a>', re.I)
PHONE_RE = re.compile(r"(?:Tel</[^>]+>\s*|Tel\s+)([0-9][0-9 \-]{6,})", re.I)


def skip_name(name: str) -> bool:
    low = name.lower()
    return is_chain(name) or any(w in low for w in SKIP_WORDS)


def fetch(url: str, client: httpx.Client) -> str:
    r = client.get(url, follow_redirects=True, timeout=30)
    r.raise_for_status()
    return r.text


def list_members(html: str) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for mid, name in MEMBER_RE.findall(html):
        name = html_lib.unescape(re.sub(r"\s+", " ", name).strip())
        if not name or mid in seen or skip_name(name):
            continue
        seen.add(mid)
        out.append((mid, name))
    return out


def parse_detail(html: str, name: str) -> dict[str, str]:
    email = ""
    for m in EMAIL_RE.finditer(html):
        cand = m.group(0).lower()
        if "jewelry.org.hk" in cand or "firmstudio" in cand:
            continue
        email = cand
        break
    website = ""
    wm = re.search(
        r'Website</[^>]+>\s*<a[^>]+href="(https?://[^"]+)"', html, re.I)
    if wm:
        website = wm.group(1).strip()
    phone = ""
    pm = PHONE_RE.search(html)
    if pm:
        phone = "+852 " + re.sub(r"\s+", " ", pm.group(1)).strip()
    address = ""
    am = re.search(r"Address</[^>]+>\s*(.*?)</(?:p|div|li|td)", html, re.I | re.S)
    if am:
        address = re.sub(r"<[^>]+>", " ", am.group(1))
        address = re.sub(r"\s+", " ", address).strip(" ,")
    person = ""
    cm = re.search(r"Contact Person</[^>]+>\s*([^<\n]+)", html, re.I)
    if cm:
        person = re.sub(r"\s+", " ", cm.group(1)).strip()
        person = re.sub(r"^(Mr\.|Mrs\.|Ms\.|Miss)\s+", "", person, flags=re.I)
        # Keep first name only when it looks like "Aaron Shum".
        parts = person.split()
        if parts:
            person = parts[0]
    city = "Hong Kong"
    if "Tsim Sha Tsui" in address or "TST" in address:
        city = "Tsim Sha Tsui"
    elif "Hung Hom" in address or "Hunghom" in address:
        city = "Hung Hom"
    elif "Central" in address:
        city = "Central Hong Kong"
    elif "Kowloon" in address:
        city = "Kowloon"
    return {
        "name": name,
        "person": person,
        "email": email,
        "phone": phone,
        "website": website,
        "address": address,
        "city": city,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Import HKJMA published members.")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1

    with httpx.Client(headers=HEADERS) as client:
        print("  fetching HKJMA member list ...", file=sys.stderr)
        members = list_members(fetch(LIST_URL, client))
        print(f"  {len(members)} trade members after chain/skip filter",
              file=sys.stderr)
        rows: list[list[str]] = []
        for mid, name in members:
            key = core_name(name)
            if too_similar(key, seen_names):
                continue
            try:
                html = fetch(f"{DETAIL_URL}?member_id={mid}", client)
            except Exception as e:  # noqa: BLE001
                print(f"    {name:<40} -> {type(e).__name__}", file=sys.stderr)
                time.sleep(args.delay)
                continue
            rec = parse_detail(html, name)
            em, ph = rec["email"], rec["phone"]
            if not (em or ph or rec["website"]):
                print(f"    {name:<40} -> (no contact)", file=sys.stderr)
                time.sleep(args.delay)
                continue
            pk = phone_key(ph) if ph else ""
            if (em and em in seen_emails) or (pk and pk in seen_phones):
                seen_names.add(key)
                time.sleep(args.delay)
                continue
            seen_names.add(key)
            if em:
                seen_emails.add(em)
            if pk:
                seen_phones.add(pk)
            rows.append([
                "", rec["person"], rec["name"], "Hong Kong", rec["city"],
                rec["address"], em, ph, "", rec["website"],
            ])
            print(f"    {name:<40} -> {em or ph or rec['website']}")
            if args.limit and len(rows) >= args.limit:
                break
            time.sleep(args.delay)

    if not rows:
        print("\n  No new HKJMA prospects.", file=sys.stderr)
        return
    if args.dry_run:
        print(f"\n  {len(rows)} new (dry run; nothing written)")
        return
    append_rows(csv_path, rows, next_no)
    print(f"\n  Appended {len(rows)} new HKJMA prospect(s) to {csv_path}")


if __name__ == "__main__":
    main()
