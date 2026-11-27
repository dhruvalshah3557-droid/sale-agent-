"""List every tab in the spreadsheet with its row and column count.

Helps confirm which tab the sync wrote to, especially when the sheet already
had a tab under a different name.

    .venv/bin/python scripts/sheet_verify.py
    .venv/bin/python scripts/sheet_verify.py --sheet-id <ID>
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
    ap = argparse.ArgumentParser(description="List the spreadsheet's tabs.")
    ap.add_argument("--key", default=(os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
                                      or str(DEFAULT_KEY)))
    ap.add_argument("--key-json", default=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"))
    ap.add_argument("--sheet-id",
                    default=(os.environ.get("GOOGLE_SHEET_ID") or DEFAULT_SHEET_ID))
    args = ap.parse_args()

    token = access_token(Path(args.key), args.key_json)
    with httpx.Client(timeout=30) as client:
        r = client.get(
            f"{SHEETS_API}/{args.sheet_id}",
            headers={"Authorization": f"Bearer {token}"},
            params={"fields": "properties.title,sheets.properties"},
        )
        r.raise_for_status()
        data = r.json()
        print(f"  Spreadsheet: {data.get('properties', {}).get('title', '?')}")
        print(f"  Id: {args.sheet_id}")
        print("  Tabs:")
        for sheet in data.get("sheets", []):
            props = sheet["properties"]
            grid = props.get("gridProperties", {})
            print(f"    - {props['title']!r}  "
                  f"({grid.get('rowCount', '?')} rows x "
                  f"{grid.get('columnCount', '?')} cols, "
                  f"index {props.get('index')})")


if __name__ == "__main__":
    sys.exit(main())
