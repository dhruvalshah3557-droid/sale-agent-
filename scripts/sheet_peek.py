"""Print the first rows of a tab, to confirm the data landed.

    .venv/bin/python scripts/sheet_peek.py --tab "End Consumer"
    .venv/bin/python scripts/sheet_peek.py --tab "Sheet1" --rows 5
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import httpx

from sheet_sync import DEFAULT_SHEET_ID, SHEETS_API, access_token

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY = PROJECT_ROOT / "data" / "service_account.json"


def main() -> None:
    ap = argparse.ArgumentParser(description="Show the top rows of a tab.")
    ap.add_argument("--key", default=(os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
                                      or str(DEFAULT_KEY)))
    ap.add_argument("--key-json", default=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"))
    ap.add_argument("--sheet-id",
                    default=(os.environ.get("GOOGLE_SHEET_ID") or DEFAULT_SHEET_ID))
    ap.add_argument("--tab", default="Sheet1")
    ap.add_argument("--rows", type=int, default=4)
    args = ap.parse_args()

    token = access_token(Path(args.key), args.key_json)
    with httpx.Client(timeout=30) as client:
        r = client.get(
            f"{SHEETS_API}/{args.sheet_id}/values/{args.tab}",
            headers={"Authorization": f"Bearer {token}"},
        )
        r.raise_for_status()
        values = r.json().get("values", [])
        print(f"  Tab {args.tab!r}: {len(values)} non-empty rows")
        for i, row in enumerate(values[: args.rows]):
            print(f"    [{i}] {row}")


if __name__ == "__main__":
    sys.exit(main())
