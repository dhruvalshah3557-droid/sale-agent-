"""Merge a discovery CSV into prospects_sheet.csv with name/email/phone dedupe.

Country-wide OSM pulls write to a separate file so they never race the main
sheet. This folds them in safely and renumbers ``sr no``.

    python scripts/merge_extra.py data/prospects_extra.csv
    python scripts/merge_extra.py data/prospects_extra.csv --dry-run
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from discover_osm import (  # noqa: E402
    COL_COMPANY,
    COL_EMAIL,
    COL_PHONE,
    CSV_PATH,
    HEADER,
    core_name,
    phone_key,
)


def load_existing(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header = rows[0] if rows else list(HEADER)
    names, emails, phones = set(), set(), set()
    for row in rows[1:]:
        if len(row) > COL_COMPANY and row[COL_COMPANY].strip():
            names.add(core_name(row[COL_COMPANY]))
        if len(row) > COL_EMAIL and row[COL_EMAIL].strip():
            emails.add(row[COL_EMAIL].strip().lower())
        if len(row) > COL_PHONE and row[COL_PHONE].strip():
            phones.add(phone_key(row[COL_PHONE]))
    return header, rows[1:], names, emails, phones


def merge(extra_path: Path, csv_path: Path, dry_run: bool = False) -> dict:
    if not csv_path.is_file():
        sys.exit(f"  No main CSV: {csv_path}")
    if not extra_path.is_file():
        sys.exit(f"  No extra CSV: {extra_path}")

    header, existing, names, emails, phones = load_existing(csv_path)
    with extra_path.open(newline="", encoding="utf-8") as f:
        extra = list(csv.reader(f))
    if extra and extra[0] and extra[0][0] == header[0]:
        extra = extra[1:]

    added = []
    skipped = 0
    for row in extra:
        if len(row) <= COL_COMPANY or not row[COL_COMPANY].strip():
            skipped += 1
            continue
        name = core_name(row[COL_COMPANY])
        email = row[COL_EMAIL].strip().lower() if len(row) > COL_EMAIL else ""
        phone = phone_key(row[COL_PHONE]) if len(row) > COL_PHONE else ""
        if (name in names
                or (email and email in emails)
                or (phone and phone in phones)):
            skipped += 1
            continue
        names.add(name)
        if email:
            emails.add(email)
        if phone:
            phones.add(phone)
        added.append(row)

    if dry_run:
        print(f"  Would add {len(added)}, skip {skipped} duplicates.")
        return {"added": len(added), "skipped": skipped}

    next_no = len(existing) + 1
    for row in added:
        row = list(row)
        row[0] = str(next_no)
        next_no += 1
        existing.append(row)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(existing)
    print(f"  Added {len(added)} new, skipped {skipped}. Total {len(existing)}.")
    return {"added": len(added), "skipped": skipped, "total": len(existing)}


def main() -> None:
    ap = argparse.ArgumentParser(description="Merge extra discovery rows into the sheet.")
    ap.add_argument("extra", nargs="?", default="data/prospects_extra.csv")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    merge(Path(args.extra), Path(args.csv), dry_run=args.dry_run)


if __name__ == "__main__":
    main()
