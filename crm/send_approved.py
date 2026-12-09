"""Send only CRM drafts the user has approved. Never auto-send.

    python -m crm.send_approved --via gmail --pause 45
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import importlib.util  # noqa: E402

from crm.store import Crm  # noqa: E402


def _campaign():
    path = PROJECT_ROOT / "scripts" / "send_campaign.py"
    spec = importlib.util.spec_from_file_location("send_campaign", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_campaign_mod = None


def campaign():
    global _campaign_mod
    if _campaign_mod is None:
        _campaign_mod = _campaign()
    return _campaign_mod


async def run(via: str, pause: float, dry_run: bool, require_verified: bool = False) -> int:
    crm = Crm()
    queue = crm.list_drafts(status="approved", page_size=300)["rows"]
    if not queue:
        print("No approved drafts. Nothing to send.")
        return 0
    camp = campaign()
    env = camp.load_env(via)
    sent_box = camp.ImapSentBox(env) if not dry_run else None
    n = 0
    for row in queue:
        email = (row.get("email") or "").strip().lower()
        if not email or crm.is_suppressed(email):
            print(f"  skip {row['company_name']}: suppressed or no email")
            continue
        if require_verified and (row.get("email_status") or "") != "verified":
            print(f"  skip {row['company_name']}: email not verified "
                  f"({row.get('email_status') or 'unpublished'})")
            continue
        if dry_run:
            print(f"  DRY {email}  {row['company_name']}")
            n += 1
            continue
        try:
            await camp.send_one(
                env, email, row["subject"], row["body_html"], row["body_text"],
                sent_box=sent_box,
            )
            crm.mark_sent(row["id"], "sent", note=f"via {via}")
            print(f"  sent {email}  {row['company_name']}")
            n += 1
        except Exception as exc:
            note = str(exc)
            crm.mark_sent(row["id"], "failed", note=note)
            print(f"  FAIL {email}: {note}")
            if "5.7.1" in note or "Unsolicited" in note:
                print("  Stopping batch after unsolicited / 5.7.1.")
                break
        if pause:
            await asyncio.sleep(pause)
    if sent_box:
        sent_box.close()
    print(f"Done. {n} sent.")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description="Send approved Colour Diam CRM drafts only.")
    ap.add_argument("--via", choices=["gmail", "brevo"], default="gmail")
    ap.add_argument("--pause", type=float, default=45)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--require-verified", action="store_true",
                    help="Only send drafts whose prospect email_status is 'verified'")
    args = ap.parse_args()
    asyncio.run(run(args.via, args.pause, args.dry_run, args.require_verified))


if __name__ == "__main__":
    main()
