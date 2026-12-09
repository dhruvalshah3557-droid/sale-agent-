"""Extract South-East Asia jewellery places (with contacts) from Overture Maps.

Overture Maps is a free, open, keyless places dataset. This streams the
`places` theme one Parquet part at a time, keeps only jewellery-related rows
inside the PH/ID/VN bounding boxes, and appends them to a CSV so partial
progress survives interruptions.

Data licence: Overture Maps Foundation, CDLA-Permissive-2.0.
Docs: https://docs.overturemaps.org
"""
from __future__ import annotations

import csv
import re
import sys
import time
import urllib.request
from pathlib import Path

import duckdb

RELEASE = "2026-11-18.0"
BASE = "https://overturemaps-us-west-2.s3.amazonaws.com/"
PREFIX = f"release/{RELEASE}/theme=places/type=place/"
OUT = Path("data/overture_sea_jewelry.csv")

# PH, ID, VN bounding boxes: (xmin, ymin, xmax, ymax)
BOXES = [
    (116.0, 4.5, 127.0, 21.5),    # Philippines
    (95.0, -11.0, 141.0, 6.5),    # Indonesia
    (102.0, 8.0, 110.0, 23.5),    # Vietnam
]

COLUMNS = ["name", "cat", "basic_category", "emails", "websites", "phones",
           "socials", "locality", "region", "country", "lon", "lat",
           "operating_status"]


def bbox_sql() -> str:
    parts = [f"(bbox.xmin BETWEEN {a} AND {c} AND bbox.ymin BETWEEN {b} AND {d})"
             for a, b, c, d in BOXES]
    return " OR ".join(parts)


def list_files() -> list[str]:
    xml = urllib.request.urlopen(
        BASE + "?list-type=2&prefix=" + PREFIX, timeout=60).read().decode()
    keys = re.findall(r"<Key>([^<]+)</Key>", xml)
    return [BASE + k for k in keys if k.endswith(".parquet")]


def main() -> int:
    csv.field_size_limit(sys.maxsize)
    urls = list_files()
    print(f"{len(urls)} parts", flush=True)
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    con.execute("SET threads=4; SET preserve_insertion_order=false; "
                "SET memory_limit='2GB';")

    write_header = not OUT.exists()
    total = 0
    with OUT.open("a", newline="") as fh:
        writer = csv.writer(fh)
        if write_header:
            writer.writerow(COLUMNS)
        for i, url in enumerate(urls, 1):
            q = f"""
            SELECT names.primary AS name, taxonomy.primary AS cat,
              basic_category,
              array_to_string(emails, ';') AS emails,
              array_to_string(websites, ';') AS websites,
              array_to_string(phones, ';') AS phones,
              array_to_string(socials, ';') AS socials,
              addresses[1].locality AS locality,
              addresses[1].region AS region,
              addresses[1].country AS country,
              round(bbox.xmin, 5) AS lon, round(bbox.ymin, 5) AS lat,
              operating_status
            FROM read_parquet('{url}')
            WHERE ({bbox_sql()})
              AND (basic_category ILIKE '%jewel%'
                   OR taxonomy.primary ILIKE '%jewel%')
            """
            t = time.time()
            rows = con.execute(q).fetchall()
            writer.writerows(rows)
            fh.flush()
            total += len(rows)
            print(f"[{i}/{len(urls)}] +{len(rows)} rows "
                  f"({time.time() - t:.0f}s) total={total}", flush=True)
    print(f"DONE total={total} -> {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
