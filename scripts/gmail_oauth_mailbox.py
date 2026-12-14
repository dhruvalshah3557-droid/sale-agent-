"""Mint a Gmail API refresh token for one of the extra sending mailboxes.

Gmail silently drops SMTP AUTH from shared CI runner IPs (535 /
SMTPServerDisconnected), so the email01/02/03 pipes send through the Gmail
REST API with OAuth2 instead. Each mailbox needs its own refresh token; this
script runs the one-time browser sign-in and prints the token so you can paste
it into GitHub Actions secrets.

Prerequisites (one time):
  1. Google Cloud project with the Gmail API enabled.
  2. OAuth client of type "Desktop app"; put its id/secret in .env as
     GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET.
  3. The mailbox must be a real Workspace user (not an alias) that can sign in.

Usage (run once per mailbox, signing in as that mailbox):
  .venv/bin/python scripts/gmail_oauth_mailbox.py marketing01@colourdiam.com
  .venv/bin/python scripts/gmail_oauth_mailbox.py marketing02@colourdiam.com
  .venv/bin/python scripts/gmail_oauth_mailbox.py marketing03@colourdiam.com

Copy each printed refresh token into the matching secret:
  marketing01@ -> EMAIL_01_REFRESH_TOKEN
  marketing02@ -> EMAIL_02_REFRESH_TOKEN
  marketing03@ -> EMAIL_03_REFRESH_TOKEN
Also set EMAIL_01 / EMAIL_02 / EMAIL_03 to the addresses themselves.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def _read_dotenv() -> None:
    import os
    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def main() -> None:
    import os

    from sellbird.integrations.gmail import client_config_problem, run_auth_flow

    _read_dotenv()
    if len(sys.argv) < 2 or "@" not in sys.argv[1]:
        sys.exit("Usage: gmail_oauth_mailbox.py <mailbox@colourdiam.com>")
    address = sys.argv[1].strip().lower()
    client_id = (os.getenv("GMAIL_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GMAIL_CLIENT_SECRET") or "").strip()
    problem = client_config_problem(client_id, client_secret)
    if problem:
        sys.exit(problem + "\nSet GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in .env first "
                 "(Google Cloud Console -> APIs & Services -> Credentials -> "
                 "OAuth client, Desktop app).")

    captured: dict = {}
    ok = run_auth_flow(
        client_id, client_secret,
        save=lambda record: captured.update(record),
        expected_address=address,
    )
    if not ok or not captured.get("refresh_token"):
        sys.exit("Authorization did not complete; no token to print.")

    token = captured["refresh_token"]
    print("\n" + "=" * 64)
    print(f"Refresh token for {address}:")
    print(token)
    print("=" * 64)
    print("Add it to GitHub Actions secrets as the matching EMAIL_0N_REFRESH_TOKEN,")
    print("and set EMAIL_0N to this address. Keep it secret; it grants send access.")


if __name__ == "__main__":
    main()
