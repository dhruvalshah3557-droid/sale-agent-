"""Scan every prospect domain for dead email (null-MX / NXDOMAIN) and record
them in data/blocked_domains.txt so the sender never wastes a send on them.

    .venv/bin/python scripts/scan_blocked_domains.py
"""

from __future__ import annotations

import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import dns.resolver

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "data" / "prospects_sheet.csv"
BLOCK = ROOT / "data" / "blocked_domains.txt"


def classify(domain: str) -> tuple[str, str]:
    try:
        ans = dns.resolver.resolve(domain, "MX", lifetime=5)
        exchanges = [str(x.exchange).rstrip(".") for x in ans]
        if not exchanges or all(e in ("", ".") for e in exchanges):
            return domain, "null-mx"
        return domain, "ok"
    except dns.resolver.NXDOMAIN:
        return domain, "nxdomain"
    except dns.resolver.NoAnswer:
        try:
            dns.resolver.resolve(domain, "A", lifetime=5)
            return domain, "no-mx"
        except Exception:
            return domain, "dead"
    except Exception:
        return domain, "err"


def main() -> int:
    domains: set[str] = set()
    with CSV.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            e = (r.get("email address") or "").strip().lower()
            if "@" in e:
                d = e.split("@")[-1].strip()
                if d:
                    domains.add(d)
    existing = set()
    if BLOCK.is_file():
        existing = {ln.strip().lower() for ln in BLOCK.read_text().splitlines()
                    if ln.strip() and not ln.strip().startswith("#")}
    todo = [d for d in domains if d not in existing]
    print(f"  {len(domains)} domains, {len(existing)} already blocked, "
          f"checking {len(todo)} ...", file=sys.stderr)

    bad: list[tuple[str, str]] = []
    counts: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=30) as ex:
        for d, st in ex.map(classify, todo):
            counts[st] = counts.get(st, 0) + 1
            if st in ("null-mx", "nxdomain", "dead"):
                bad.append((d, st))
    print(f"  results: {counts}", file=sys.stderr)

    if bad:
        with BLOCK.open("a", encoding="utf-8") as f:
            for d, _ in sorted(bad):
                f.write(d + "\n")
    total = len(existing) + len(bad)
    print(f"  appended {len(bad)} dead domain(s); block file now ~{total} entries")
    for d, st in sorted(bad)[:20]:
        print(f"    {st:9} {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
