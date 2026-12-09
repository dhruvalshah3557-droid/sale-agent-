"""Verify prospect emails against a self-hosted Reacher instance.

Reacher (https://github.com/reacher-email/reacher) is an open-source, self-hosted
email verifier. It replaces the paid Reoon / ZeroBounce keys for the common case:
run it on your own box and the per-check cost is zero.

This script reads prospects from the Colour Diam CRM, sends each published
address to Reacher's ``POST /v0/check_email`` endpoint, and writes the result
back to ``prospects.email_status``:

    safe    -> verified   (deliverable; the only status a send gate should trust)
    risky   -> risky      (catch-all / accept-all; deliverable but unconfirmed)
    invalid -> invalid    (hard bounce; never send)
    unknown -> unknown    (Reacher could not decide; treat as unverified)

Nothing here sends email. Run ``python -m crm.send_approved --require-verified``
afterwards to send only the ``verified`` rows.

    .venv/bin/python scripts/verify_reacher.py --dry-run --limit 20
    .venv/bin/python scripts/verify_reacher.py --limit 300 --pause 0.5

Reacher URL defaults to ``http://localhost:8080``; override with
``--reacher-url`` or ``REACHER_API_URL`` in ``.env``. If your instance sits
behind an API key, set ``REACHER_API_KEY`` and it is sent as ``Authorization:
Bearer``.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from crm.db import connect  # noqa: E402

DEFAULT_URL = "http://localhost:8080"

# Reacher's ``is_reachable`` -> the status we store on the prospect row.
REACHABILITY = {
    "safe": "verified",
    "risky": "risky",
    "invalid": "invalid",
    "unknown": "unknown",
}

# Statuses that mean "worth checking". Anything already verified/invalid is left
# alone unless --recheck is passed.
TODO_STATUSES = ("published", "unknown", "risky")


def _read_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def check_email(client: httpx.Client, base_url: str, email: str) -> str:
    """Return the stored status for one address. Network errors -> 'unknown'."""
    url = base_url.rstrip("/") + "/v0/check_email"
    try:
        r = client.post(url, json={"to_email": email})
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001 - one bad address must not stop the run
        print(f"    {email:<40} -> error: {exc}", file=sys.stderr)
        return "unknown"
    reachable = (data.get("is_reachable") or "").strip().lower()
    return REACHABILITY.get(reachable, "unknown")


def _select(conn, statuses: tuple[str, ...], limit: int) -> list[tuple[int, str, str]]:
    placeholders = ",".join("?" for _ in statuses)
    sql = (
        "SELECT id, company_name, email FROM prospects "
        f"WHERE email_status IN ({placeholders}) "
        "AND email != '' AND email LIKE '%@%' "
        "ORDER BY score DESC, id"
    )
    params: list = list(statuses)
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [(r["id"], r["company_name"] or "", r["email"]) for r in conn.execute(sql, params)]


def run(
    base_url: str,
    api_key: str,
    limit: int,
    pause: float,
    dry_run: bool,
    recheck: bool,
) -> dict:
    _read_dotenv()
    base_url = base_url or os.getenv("REACHER_API_URL", DEFAULT_URL)
    api_key = api_key or os.getenv("REACHER_API_KEY", "")

    statuses = ("published", "unknown", "risky", "verified", "invalid") if recheck else TODO_STATUSES
    conn = connect()
    todo = _select(conn, statuses, limit)
    if not todo:
        print("  No prospects to verify.", file=sys.stderr)
        return {"checked": 0, "counts": {}}

    print(f"  {len(todo)} address(es) to verify via {base_url} ...", file=sys.stderr)
    counts: dict[str, int] = {}
    with httpx.Client(headers=_headers(api_key), timeout=20) as client:
        for pid, company, email in todo:
            status = check_email(client, base_url, email)
            counts[status] = counts.get(status, 0) + 1
            print(f"    {company:<30} {email:<40} -> {status}", flush=True)
            if not dry_run:
                conn.execute(
                    "UPDATE prospects SET email_status = ? WHERE id = ?",
                    (status, pid),
                )
                conn.commit()
            if pause:
                time.sleep(pause)

    if not dry_run:
        conn.execute(
            "INSERT INTO activity (kind, message) VALUES (?,?)",
            ("verify", f"Reacher verified {len(todo)} address(es): {counts}"),
        )
        conn.commit()
    conn.close()
    print(f"\n  Done. {counts}", file=sys.stderr)
    if dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
    return {"checked": len(todo), "counts": counts}


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify CRM emails with a self-hosted Reacher.")
    ap.add_argument("--reacher-url", default="", help="Reacher base URL (default REACHER_API_URL or http://localhost:8080)")
    ap.add_argument("--api-key", default="", help="Bearer token if your Reacher requires one")
    ap.add_argument("--limit", type=int, default=0, help="Max addresses to check (0 = all)")
    ap.add_argument("--pause", type=float, default=0.5, help="Seconds between checks")
    ap.add_argument("--recheck", action="store_true", help="Re-check addresses already verified/invalid")
    ap.add_argument("--dry-run", action="store_true", help="Print results without writing")
    args = ap.parse_args()
    run(args.reacher_url, args.api_key, args.limit, args.pause, args.dry_run, args.recheck)


if __name__ == "__main__":
    main()
