"""Discover jewellers via the official Overture Maps CLI (keyless, open data).

Downloads the ``place`` theme for one or more bounding boxes with the official
``overturemaps`` CLI into a local GeoParquet, then filters jewellery categories
and appends rows that have an email/website/phone to the prospect sheet.

    # one box: xmin,ymin,xmax,ymax  (Metro Manila)
    python scripts/overture_discover.py --bbox 120.9,14.4,121.1,14.75 --country Philippines

    # dry run: show what would be added, write nothing
    python scripts/overture_discover.py --bbox 120.9,14.4,121.1,14.75 --dry-run

Data licence: Overture Maps Foundation, per-theme (CDLA-Permissive-2.0).
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from discover_osm import CSV_PATH, append_rows, load_existing  # noqa: E402

FREE = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com"}


def _first_email(r: dict) -> str:
    for e in re.split(r"[;,]", r.get("emails") or ""):
        e = e.strip()
        if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e):
            return e
    return ""


def download(bbox: str, out: Path) -> None:
    cmd = ["overturemaps", "download", f"--bbox={bbox}", "-f", "geoparquet",
           "-o", str(out), "-t", "place"]
    print("  $", " ".join(cmd))
    subprocess.run(cmd, check=True)


def extract(parquet: Path) -> list[dict]:
    con = duckdb.connect()
    q = f"""
    SELECT names.primary AS name, taxonomy.primary AS cat, basic_category,
           array_to_string(emails,';') AS emails,
           array_to_string(websites,';') AS websites,
           array_to_string(phones,';') AS phones,
           addresses[1].locality AS locality, addresses[1].country AS country
    FROM read_parquet('{parquet}')
    WHERE basic_category ILIKE '%jewel%' OR taxonomy.primary ILIKE '%jewel%'
    """
    cols = [d[0] for d in con.execute(q).description]
    return [dict(zip(cols, row)) for row in con.execute(q).fetchall()]


def main() -> int:
    ap = argparse.ArgumentParser(description="Overture Maps CLI discovery")
    ap.add_argument("--bbox", action="append", required=True,
                    help="xmin,ymin,xmax,ymax (repeatable)")
    ap.add_argument("--country", default="", help="country label to store")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    p = Path(str(CSV_PATH))
    existing, names, emails, phones = load_existing(p)
    started = (len(existing) - 1 if existing else 0) + 1

    added = 0
    seen = set(emails)
    for bbox in args.bbox:
        tmpdir = Path(tempfile.mkdtemp())
        pq = tmpdir / "place.parquet"
        try:
            download(bbox, pq)
            rows = extract(pq)
        except Exception as exc:
            print(f"  ! bbox {bbox} failed: {type(exc).__name__}: {exc}")
            continue
        batch = []
        for r in rows:
            em = _first_email(r)
            nm = (r.get("name") or "").strip()
            if not em or not nm or em.lower() in seen:
                continue
            seen.add(em.lower())
            country = r.get("country") or args.country
            addr = " ".join(x for x in [r.get("locality")] if x)
            batch.append(["", "", nm, country, r.get("locality") or "", addr,
                          em, (r.get("phones") or "").split(";")[0].strip(),
                          "", (r.get("websites") or "").split(";")[0].strip()])
            if args.limit and added + len(batch) >= args.limit:
                break
        if args.dry_run:
            print(f"  bbox {bbox}: {len(batch)} new rows (dry run)")
        else:
            append_rows(p, batch, started + added)
        added += len(batch)
        if args.limit and added >= args.limit:
            break

    print(f"{'would add' if args.dry_run else 'added'} {added} prospects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
