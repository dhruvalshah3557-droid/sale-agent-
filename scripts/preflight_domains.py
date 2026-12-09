"""Preflight sending domains for SPF/DMARC/MX health before spending quota.

Uses ``checkdmarc`` (installed). Checks your own sending domains and a sample
of prospect domains, so misconfigured auth or dead domains are caught before a
send run. DNS-only, no email is sent.

    python scripts/preflight_domains.py
    python scripts/preflight_domains.py --domains colourdiam.com --sample 30
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

import checkdmarc

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHEET = PROJECT_ROOT / "data" / "prospects_sheet.csv"
FREE = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
        "icloud.com", "aol.com", "msn.com", "yahoo.com.ph", "yahoo.com.vn",
        "gmaail.com", "gmail.co", "gmx.de", "web.de", "orange.fr", "free.fr"}


def _norm(result) -> dict:
    if isinstance(result, list):
        return result[0] if result else {}
    return result or {}


def check_one(domain: str) -> dict:
    try:
        raw = checkdmarc.check_domains([domain], timeout=5, retries=1,
                                       skip_tls=True)
    except Exception as exc:  # network/parse failure: record, don't crash
        return {"domain": domain, "error": f"{type(exc).__name__}: {exc}",
                "mx": False, "spf": False, "dmarc": False}
    d = _norm(raw)
    mx = bool((d.get("mx") or {}).get("hosts"))
    spf = bool((d.get("spf") or {}).get("record")) or bool(d.get("spf"))
    dmarc = d.get("dmarc") or {}
    dmarc_ok = bool(dmarc.get("record")) and not dmarc.get("valid") is False
    return {
        "domain": domain,
        "mx": mx,
        "spf": spf,
        "dmarc": bool(dmarc_ok),
        "dmarc_policy": (dmarc.get("tags") or {}).get("p") if isinstance(dmarc, dict) else None,
        "error": (d.get("mx") or {}).get("error") or d.get("error") or "",
    }


def prospect_domains(sample: int) -> list[str]:
    if not SHEET.is_file():
        return []
    seen: list[str] = []
    with SHEET.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            email = (row.get("email address") or "").strip().lower()
            m = re.match(r"^[^@\s]+@([^@\s]+\.[^@\s]+)$", email)
            if not m:
                continue
            dom = m.group(1)
            if dom in FREE or dom in seen:
                continue
            seen.append(dom)
            if len(seen) >= sample:
                break
    return seen


def main() -> int:
    ap = argparse.ArgumentParser(description="SPF/DMARC/MX preflight")
    ap.add_argument("--domains", default="colourdiam.com",
                    help="comma-separated domains to always check")
    ap.add_argument("--sample", type=int, default=20,
                    help="how many prospect domains to sample from the sheet")
    ap.add_argument("--out", default=str(PROJECT_ROOT / "data" / "preflight_domains.json"))
    args = ap.parse_args()

    domains = [d.strip() for d in args.domains.split(",") if d.strip()]
    domains += [d for d in prospect_domains(args.sample) if d not in domains]

    results = [check_one(d) for d in domains]
    Path(args.out).write_text(json.dumps(results, indent=2))

    ok = sum(1 for r in results if r["mx"])
    fm = [r for r in results if not r["mx"]]
    print(f"Checked {len(results)} domains; {ok} have MX; {len(fm)} dead/no-MX.")
    for r in results:
        flag = "OK " if r["mx"] else "DEAD"
        print(f"  [{flag}] {r['domain']:<32} mx={int(r['mx'])} "
              f"spf={int(r['spf'])} dmarc={int(r['dmarc'])} {r['error']}")
    print(f"JSON -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
