"""Sync a prospect CSV into a Google Sheet tab using a service account.

Works for any sheet layout: the header is read from the CSV, so the trade
prospect list and the end-consumer list can each have their own columns. The
tab is created if it does not exist, and rows are deduped by email (then by
company name, when the sheet has one).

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
  .venv/bin/python scripts/sheet_sync.py --csv data/end_consumer_sheet.csv \\
      --tab "End Consumer"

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

# Column names that mean "the company" and "the email", when present.
COMPANY_KEYS = ("company name", "company")
EMAIL_KEYS = ("email address", "email")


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


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    """Return (header, rows) from the CSV, preserving its own columns."""
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = [r for r in reader if any(cell.strip() for cell in r)]
    if not rows:
        return [], []
    header = [h.strip() for h in rows[0]]
    width = len(header)
    data = [(r + [""] * width)[:width] for r in rows[1:]]
    return header, data


def _col(header: list[str], keys: tuple[str, ...]) -> int | None:
    lowered = [h.lower() for h in header]
    for key in keys:
        if key in lowered:
            return lowered.index(key)
    return None


def _dedupe_keys(header: list[str]) -> tuple[int | None, int | None]:
    return _col(header, COMPANY_KEYS), _col(header, EMAIL_KEYS)


def plan_append(existing: list[list[str]], new_rows: list[list[str]],
                header: list[str]) -> list[list[str]]:
    """Return the rows to append, skipping ones already in the sheet.

    A row is a duplicate when its email, or its company name, already appears
    in ``existing``. The returned rows carry a sequential "sr no" in column 0
    continuing from the existing row count.
    """
    company_i, email_i = _dedupe_keys(header)
    seen: set[tuple[str, str]] = set()
    for row in existing[1:]:
        if company_i is not None and company_i < len(row):
            name = row[company_i].strip().lower()
            if name:
                seen.add(("name", name))
        if email_i is not None and email_i < len(row):
            email = row[email_i].strip().lower()
            if email:
                seen.add(("email", email))

    to_add: list[list[str]] = []
    next_no = _last_serial(existing)
    for row in new_rows:
        name = row[company_i].strip().lower() if company_i is not None else ""
        email = row[email_i].strip().lower() if email_i is not None else ""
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


def ensure_tab(client: httpx.Client, sheet_id: str, token: str, tab: str) -> None:
    """Create the tab if it does not exist. Idempotent."""
    url = f"{SHEETS_API}/{sheet_id}"
    r = client.get(url, headers={"Authorization": f"Bearer {token}"},
                   params={"fields": "sheets.properties.title"})
    r.raise_for_status()
    titles = {s["properties"]["title"] for s in r.json().get("sheets", [])}
    if tab in titles:
        return
    body = {"requests": [{"addSheet": {"properties": {"title": tab}}}]}
    r = client.post(f"{url}:batchUpdate",
                    headers={"Authorization": f"Bearer {token}"}, json=body)
    r.raise_for_status()


def sheet_rows(client: httpx.Client, sheet_id: str, token: str,
               tab: str) -> list[list[str]]:
    url = f"{SHEETS_API}/{sheet_id}/values/{tab}"
    r = client.get(url, headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return r.json().get("values", [])


CHUNK_ROWS = 10000


def _chunks(rows: list[list[str]], size: int = CHUNK_ROWS):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def write_rows(client: httpx.Client, sheet_id: str, token: str, tab: str,
               rows: list[list[str]]) -> None:
    """Overwrite a tab, in chunks so large tabs stay under the API payload cap."""
    for chunk in _chunks(rows):
        url = (f"{SHEETS_API}/{sheet_id}/values/{tab}"
               "?valueInputOption=RAW")
        r = client.put(url, headers={"Authorization": f"Bearer {token}"},
                       json={"values": chunk})
        r.raise_for_status()


def append_rows(client: httpx.Client, sheet_id: str, token: str, tab: str,
                rows: list[list[str]]) -> None:
    for chunk in _chunks(rows):
        url = (f"{SHEETS_API}/{sheet_id}/values/{tab}:append"
               "?valueInputOption=RAW&insertDataOption=INSERT_ROWS")
        r = client.post(url, headers={"Authorization": f"Bearer {token}"},
                        json={"values": chunk})
        r.raise_for_status()


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync a CSV into a Google Sheet tab.")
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
                    help="Overwrite the tab instead of appending new rows")
    ap.add_argument("--dry-run", action="store_true", help="Show what would change")
    ap.add_argument("--quiet", action="store_true", help="Do not print row details")
    args = ap.parse_args()
    args.quiet = args.quiet or os.environ.get('GITHUB_ACTIONS') == 'true'

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    if not args.sheet_id:
        sys.exit("\n  No spreadsheet id. Set GOOGLE_SHEET_ID or pass --sheet-id.\n")
    header, new_rows = read_csv(csv_path)
    if not header:
        sys.exit("\n  The CSV has no header.\n")

    token = access_token(Path(args.key), args.key_json)
    with httpx.Client(timeout=30) as client:
        if not args.dry_run:
            ensure_tab(client, args.sheet_id, token, args.tab)
        existing = sheet_rows(client, args.sheet_id, token, args.tab)
        if args.replace:
            payload = [header] + new_rows
            if not args.quiet:
                print(f"  Replacing '{args.tab}' with {len(new_rows)} rows.")
            if not args.dry_run:
                write_rows(client, args.sheet_id, token, args.tab, payload)
                if not args.quiet:
                    print("  Done.")
            return

        to_add = plan_append(existing, new_rows, header)
        if not to_add:
            print("  Nothing new to add; the sheet is already up to date.")
            return
        print(f"  Adding {len(to_add)} new row(s) to '{args.tab}'.")
        if not args.quiet:
            for row in to_add:
                label = row[2] if len(row) > 2 else row[0]
                print(f"    {row[0]:>3}  {label}")
        if args.dry_run:
            return
        if not existing:
            write_rows(client, args.sheet_id, token, args.tab, [header] + to_add)
        else:
            append_rows(client, args.sheet_id, token, args.tab, to_add)
        print("  Done.")


if __name__ == "__main__":
    main()
