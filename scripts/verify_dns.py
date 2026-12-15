"""Mark prospect emails as invalid when their domain cannot receive mail.

The self-hosted Reacher verifier (see ``verify_reacher.py``) proves a mailbox
exists by speaking SMTP, but that needs port 25 — blocked on this sandbox and
on GitHub Actions — and a container runtime, which this box does not have. This
script is the honest fallback that *does* run here: it checks the domain's DNS
and marks an address ``invalid`` only when the domain provably cannot receive
mail (NXDOMAIN, a null MX, or no address record at all). Everything else is
left untouched, because a live MX does NOT prove the mailbox exists — only
Reacher (or a paid HTTP verifier) can set ``verified``.

    .venv/bin/python scripts/verify_dns.py --dry-run
    .venv/bin/python scripts/verify_dns.py --limit 200

Nothing here sends email. Run ``python -m crm.send_approved --require-verified``
afterwards to send only rows a real verifier has blessed.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from crm.db import connect  # noqa: E402

FREE_PROVIDERS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "hotmail.com",
    "outlook.com", "live.com", "msn.com", "icloud.com", "me.com", "aol.com",
    "gmx.com", "gmx.de", "gmx.net", "web.de", "mail.com", "yandex.com",
    "yandex.ru", "proton.me", "protonmail.com", "qq.com", "163.com", "126.com",
}

TODO_STATUSES = ("published", "unknown", "risky")


def _resolver():
    import dns.resolver
    return dns.resolver


def check_domain(domain: str) -> tuple[str, bool | None, str]:
    """(domain, mailable, why). mailable is False only when provably dead,
    True when a usable MX exists, None when DNS could not decide."""
    r = _resolver()
    try:
        ans = r.resolve(domain, "MX", lifetime=5)
        exchanges = [str(x.exchange).rstrip(".") for x in ans]
        if not exchanges or all(e in ("", ".") for e in exchanges):
            return domain, False, "null-mx"
        return domain, True, "ok"
    except r.NXDOMAIN:
        return domain, False, "nxdomain"
    except r.NoAnswer:
        try:
            r.resolve(domain, "A", lifetime=5)
            return domain, None, "no-mx"
        except Exception:
            return domain, False, "dead"
    except Exception:
        return domain, None, "dns-error"


def _select(conn: sqlite3.Connection, limit: int) -> list[tuple[int, str, str]]:
    placeholders = ",".join("?" for _ in TODO_STATUSES)
    sql = (
        "SELECT id, company_name, email FROM prospects "
        f"WHERE email_status IN ({placeholders}) "
        "AND email != '' AND email LIKE '%@%' "
        "ORDER BY score DESC, id"
    )
    params: list = list(TODO_STATUSES)
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [(row["id"], row["company_name"] or "", row["email"]) for row in conn.execute(sql, params)]


def run(limit: int, dry_run: bool, workers: int) -> dict:
    conn = connect()
    todo = _select(conn, limit)
    if not todo:
        print("  No prospects to verify.", file=sys.stderr)
        conn.close()
        return {"checked": 0, "invalid": 0}

    domains = sorted({email.split("@")[-1].lower() for _, _, email in todo})
    print(f"  {len(todo)} address(es) across {len(domains)} domain(s); "
          f"dead-domain check (DNS only) ...", file=sys.stderr)

    verdict: dict[str, tuple[bool | None, str]] = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for domain, mailable, why in ex.map(check_domain, domains):
            verdict[domain] = (mailable, why)

    marked = 0
    counts = {"invalid": 0, "mailable": 0, "undecided": 0, "free-provider": 0}
    for pid, company, email in todo:
        domain = email.split("@")[-1].lower()
        mailable, why = verdict.get(domain, (None, "unchecked"))
        if domain in FREE_PROVIDERS:
            counts["free-provider"] += 1
            continue
        if mailable is False:
            counts["invalid"] += 1
            print(f"    {company:<32} {email:<42} -> invalid ({why})", flush=True)
            if not dry_run:
                conn.execute(
                    "UPDATE prospects SET email_status = 'invalid' WHERE id = ?",
                    (pid,),
                )
                marked += 1
        elif mailable is True:
            counts["mailable"] += 1
        else:
            counts["undecided"] += 1

    if not dry_run:
        conn.commit()
        if marked:
            conn.execute(
                "INSERT INTO activity (kind, message) VALUES (?,?)",
                ("verify", f"DNS check marked {marked} dead address(es) invalid"),
            )
            conn.commit()
    conn.close()
    print(f"\n  Done. {counts}", file=sys.stderr)
    if dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
    return {"checked": len(todo), "invalid": counts["invalid"]}


def main() -> None:
    ap = argparse.ArgumentParser(description="Mark dead-domain prospect emails invalid via DNS.")
    ap.add_argument("--limit", type=int, default=0, help="Max addresses to check (0 = all)")
    ap.add_argument("--workers", type=int, default=30, help="Parallel DNS workers")
    ap.add_argument("--dry-run", action="store_true", help="Print results without writing")
    args = ap.parse_args()
    run(args.limit, args.dry_run, args.workers)


if __name__ == "__main__":
    main()
