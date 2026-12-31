"""Pull and push private campaign data to Google Sheets.

The GitHub checkout is a temporary working copy. Google Sheets is the persistent
source of truth; this helper never commits local data files.
"""
from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
from urllib.parse import quote

import httpx

from sheet_sync import DEFAULT_KEY, DEFAULT_SHEET_ID, SHEETS_API, access_token, ensure_tab

CHUNK_ROWS = 2000


def _range(tab: str, cell: str = "A1") -> str:
    escaped = tab.replace("'", "''")
    return f"'{escaped}'!{cell}"


def _values_url(sheet_id: str, tab: str) -> str:
    return f"{SHEETS_API}/{sheet_id}/values/{_range(tab, 'A:ZZ')}"


def _read_local(path: Path) -> list[list[str]]:
    if not path.exists():
        return []
    if path.suffix.lower() == ".txt":
        return [[line.strip()] for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    with path.open(newline="", encoding="utf-8") as f:
        return [row for row in csv.reader(f) if any(cell.strip() for cell in row)]


def _write_local(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".txt":
        path.write_text("\n".join(str(row[0]) for row in rows if row and row[0]) +
                        ("\n" if rows else ""), encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def _pull(client: httpx.Client, sheet_id: str, token: str, tab: str) -> list[list[str]]:
    r = client.get(_values_url(sheet_id, tab),
                   headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return [[str(cell) for cell in row] for row in r.json().get("values", [])]


def _ensure_capacity(client: httpx.Client, sheet_id: str, token: str,
                     tab: str, rows: list[list[str]]) -> None:
    r = client.get(f"{SHEETS_API}/{sheet_id}",
                   headers={"Authorization": f"Bearer {token}"},
                   params={"fields": "sheets.properties"})
    r.raise_for_status()
    props = next((item["properties"] for item in r.json().get("sheets", [])
                  if item["properties"]["title"] == tab), None)
    if props is None:
        raise RuntimeError(f"Google Sheet tab '{tab}' was not created.")
    grid = props.get("gridProperties", {})
    row_count = max(int(grid.get("rowCount", 1000)), len(rows), 1)
    column_count = max(int(grid.get("columnCount", 26)),
                       max((len(row) for row in rows), default=1), 1)
    if (row_count > int(grid.get("rowCount", 1000)) or
            column_count > int(grid.get("columnCount", 26))):
        body = {"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": props["sheetId"],
                           "gridProperties": {"rowCount": row_count,
                                              "columnCount": column_count}},
            "fields": "gridProperties.rowCount,gridProperties.columnCount",
        }}]}
        r = client.post(f"{SHEETS_API}/{sheet_id}:batchUpdate",
                        headers={"Authorization": f"Bearer {token}"}, json=body)
        r.raise_for_status()


def _replace(client: httpx.Client, sheet_id: str, token: str,
             tab: str, rows: list[list[str]]) -> None:
    ensure_tab(client, sheet_id, token, tab)
    _ensure_capacity(client, sheet_id, token, tab, rows)
    headers = {"Authorization": f"Bearer {token}"}
    clear_url = f"{SHEETS_API}/{sheet_id}/values/{_range(tab, 'A:ZZ')}:clear"
    r = client.post(clear_url, headers=headers, json={})
    r.raise_for_status()
    for start in range(0, len(rows), CHUNK_ROWS):
        chunk = rows[start:start + CHUNK_ROWS]
        target = f"{SHEETS_API}/{sheet_id}/values/{_range(tab, f'A{start + 1}')}"
        r = client.put(target + "?valueInputOption=RAW", headers=headers,
                       json={"values": chunk})
        r.raise_for_status()


def main() -> None:
    ap = argparse.ArgumentParser(description="Use a Google Sheet as persistent campaign storage.")
    ap.add_argument("direction", choices=("pull", "push"))
    ap.add_argument("--tab", required=True)
    ap.add_argument("--csv", required=True, help="Local temporary CSV or one-column TXT path")
    ap.add_argument("--sheet-id", default=os.getenv("GOOGLE_SHEET_ID") or DEFAULT_SHEET_ID)
    ap.add_argument("--key", default=(os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE") or str(DEFAULT_KEY)))
    ap.add_argument("--key-json", default=os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON"))
    ap.add_argument("--bootstrap-existing", action="store_true",
                    help="When the tab is empty, seed it from the existing local file once.")
    ap.add_argument("--header", default="", help="Comma-separated header for a new empty tab.")
    args = ap.parse_args()

    path = Path(args.csv)
    token = access_token(Path(args.key), args.key_json)
    with httpx.Client(timeout=120) as client:
        if args.direction == "pull":
            ensure_tab(client, args.sheet_id, token, args.tab)
            rows = _pull(client, args.sheet_id, token, args.tab)
            if args.bootstrap_existing and path.is_file():
                local_rows = _read_local(path)
                if local_rows:
                    if not rows:
                        rows = local_rows
                    elif path.suffix.lower() == ".txt":
                        seen = {tuple(row) for row in rows}
                        rows.extend(row for row in local_rows if tuple(row) not in seen)
                    else:
                        header = rows[0]
                        seen = {tuple(row) for row in rows[1:]}
                        rows = [header] + rows[1:] + [
                            row for row in local_rows[1:] if tuple(row) not in seen
                        ]
                    _replace(client, args.sheet_id, token, args.tab, rows)
            if not rows and args.header:
                rows = [next(csv.reader([args.header]))]
                _replace(client, args.sheet_id, token, args.tab, rows)
            _write_local(path, rows)
            print(f"Loaded {max(0, len(rows) - (1 if args.header else 0))} rows from '{args.tab}'.")
        else:
            rows = _read_local(path)
            if not rows:
                raise SystemExit(f"No local data available to push for '{args.tab}'.")
            _replace(client, args.sheet_id, token, args.tab, rows)
            print(f"Saved {len(rows)} rows to '{args.tab}'.")


if __name__ == "__main__":
    main()
