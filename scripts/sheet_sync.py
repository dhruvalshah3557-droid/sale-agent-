"""Sync the prospect list into a Google Sheet using a service account.

Setup (one time):
  1. Google Cloud Console -> create a project (or pick one) -> enable the
     "Google Sheets API".
  2. IAM & Admin -> Service Accounts -> Create service account.
  3. Open it -> Keys -> Add key -> Create new key -> JSON -> download it.
  4. Either save it as data/service_account.json (gitignored), or paste the
     whole JSON into the GOOGLE_SERVICE_ACCOUNT_JSON env var (used by CI).
     The service account email is
     customer-data@verdant-rider-260307.iam.gserviceaccount.com.
  5. Open the sheet, click Share, and add that service account email as an
     Editor.

Then:
  .venv/bin/python scripts/sheet_sync.py --csv data/prospects_sheet.csv
  .venv/bin/python scripts/sheet_sync.py --csv data/prospects_sheet.csv --replace

In GitHub Actions, add a repository secret named GOOGLE_SERVICE_ACCOUNT_JSON
containing the full key JSON, then run the "sheet-sync" workflow.

The sheet id and range come from the URL:
  https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY = PROJECT_ROOT / "data" / "service_account.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"

DEFAULT_SHEET_ID = "116BuWk9-R5UR4Gy6DeyxCs2ugbsqbnhlSVN9TwQHx4M"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram"]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_PHONE = HEADER.index("contact number")


def _load_credentials(key_file: Path, key_json: str | None):
    """Build credentials from a JSON string, a file, or Application Default.

    Precedence: an explicit ``--key-json`` / ``GOOGLE_SERVICE_ACCOUNT_JSON``
    value wins (used by CI, where secrets are env vars), then the key file,
    then Google Application Default Credentials.
    """
    if key_json and key_json.strip():
        info = json.loads(key_json)
        return service_account.Credentials.from_service_account_info(
            info, scopes=SCOPES)
    if key_file.is_file():
        return service_account.Credentials.from_service_account_file(
            str(key_file), scopes=SCOPES)
    try:
        import google.auth
        creds, _ = google.auth.default(scopes=SCOPES)
        return creds
    except Exception:
        sys.exit(
            f"\n  No service account credentials found.\n"
            f"  Set GOOGLE_SERVICE_ACCOUNT_JSON, save the key as {key_file},\n"
            "  or pass --key /path/to/key.json (see the top of this file).\n"
        )


def access_token(key_file: Path, key_json: str | None = None) -> str:
    creds = _load_credentials(key_file, key_json)
    creds.refresh(Request())
    return creds.token


def read_csv(path: Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            rows.append([(row.get(col) or "").strip() for col in HEADER])
        return rows


def plan_append(existing: list[list[str]],
                new_rows: list[list[str]]) -> list[list[str]]:
    """Return the rows to append, skipping companies already in the sheet.

    A row is a duplicate when its company name or its email already appears in
    ``existing``. The returned rows carry a sequential "sr no" (column 0)
    continuing from the existing row count.
    """
    seen: set[tuple[str, str]] = set()
    for row in existing[1:]:
        name = (row[COL_COMPANY] if len(row) > COL_COMPANY else "").strip().lower()
        email = (row[COL_EMAIL] if len(row) > COL_EMAIL else "").strip().lower()
        if name:
            seen.add(("name", name))
        if email:
            seen.add(("email", email))

    to_add: list[list[str]] = []
    next_no = _last_serial(existing)
    for row in new_rows:
        name = row[COL_COMPANY].strip().lower()
        email = row[COL_EMAIL].strip().lower()
        if ("name", name) in seen or (email and ("email", email) in seen):
            continue
        next_no += 1
        to_add.append([str(next_no)] + row[1:])
        if name:
            seen.add(("name", name))
        if email:
            seen.add(("email", email))
    return to_add


def _last_serial(existing: list[list[str]]) -> int:
    """Highest numeric "sr no" among data rows, else the data-row count."""
    data = existing[1:]
    numbers = []
    for row in data:
        try:
            numbers.append(int(str(row[0]).strip()))
        except (ValueError, IndexError):
            continue
    return max(numbers) if numbers else len(data)


def sheet_rows(client: httpx.Client, sheet_id: str, token: str,
               tab: str) -> list[list[str]]:
    url = f"{SHEETS_API}/{sheet_id}/values/{tab}"
    r = client.get(url, headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return r.json().get("values", [])


def write_rows(client: httpx.Client, sheet_id: str, token: str, tab: str,
               rows: list[list[str]]) -> None:
    url = f"{SHEETS_API}/{sheet_id}/values/{tab}?valueInputOption=RAW"
    r = client.put(url, headers={"Authorization": f"Bearer {token}"},
                   json={"values": rows})
    r.raise_for_status()


def append_rows(client: httpx.Client, sheet_id: str, token: str, tab: str,
                rows: list[list[str]]) -> None:
    url = (f"{SHEETS_API}/{sheet_id}/values/{tab}:append"
           "?valueInputOption=RAW&insertDataOption=INSERT_ROWS")
    r = client.post(url, headers={"Authorization": f"Bearer {token}"},
                    json={"values": rows})
    r.raise_for_status()


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync prospects into a Google Sheet.")
    ap.add_argument("--csv", default=str(PROJECT_ROOT / "data" / "prospects_sheet.csv"),
                    help="CSV to upload (default: data/prospects_sheet.csv)")
    ap.add_argument("--key", default=(os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
                                      or str(DEFAULT_KEY)),
                    help="Service account JSON file (default: data/service_account.json)")
    ap.add_argument("--key-json",
                    default=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"),
                    help="Service account JSON as a string (default: "
                         "$GOOGLE_SERVICE_ACCOUNT_JSON); used in CI")
    ap.add_argument("--sheet-id",
                    default=(os.environ.get("GOOGLE_SHEET_ID") or DEFAULT_SHEET_ID),
                    help="Spreadsheet id (default: the Colour Diam sheet)")
    ap.add_argument("--tab", default="Sheet1", help="Tab name (default: Sheet1)")
    ap.add_argument("--replace", action="store_true",
                    help="Overwrite the sheet instead of appending new companies")
    ap.add_argument("--dry-run", action="store_true", help="Show what would change")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    if not args.sheet_id:
        sys.exit("\n  No spreadsheet id. Set GOOGLE_SHEET_ID or pass --sheet-id.\n")
    new_rows = read_csv(csv_path)
    if not new_rows:
        sys.exit("\n  The CSV has no rows.\n")

    token = access_token(Path(args.key), args.key_json)
    with httpx.Client(timeout=30) as client:
        existing = sheet_rows(client, args.sheet_id, token, args.tab)
        if args.replace:
            payload = [HEADER] + new_rows
            print(f"  Replacing '{args.tab}' with {len(new_rows)} rows.")
            if not args.dry_run:
                write_rows(client, args.sheet_id, token, args.tab, payload)
                print("  Done.")
            return

        # Append only companies not already present (by company name, then email).
        to_add = plan_append(existing, new_rows)

        if not to_add:
            print("  Nothing new to add; the sheet is already up to date.")
            return
        print(f"  Adding {len(to_add)} new row(s) to '{args.tab}':")
        for row in to_add:
            print(f"    {row[0]:>3}  {row[COL_COMPANY]}")
        if args.dry_run:
            return
        if not existing:
            write_rows(client, args.sheet_id, token, args.tab, [HEADER] + to_add)
        else:
            append_rows(client, args.sheet_id, token, args.tab, to_add)
        print("  Done.")


if __name__ == "__main__":
    main()
