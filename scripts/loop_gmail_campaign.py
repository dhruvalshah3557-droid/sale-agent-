"""Keep sending on Gmail at a pause, then start wave 2 on the same list.

Waits for any in-flight send_campaign.py, then:

  1. wave 1 (intro) in batches of --limit until the list is done
  2. wave 2 (follow-up) the same way

    .venv/bin/python scripts/loop_gmail_campaign.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PY = str(PROJECT_ROOT / ".venv" / "bin" / "python")
SENDER = str(PROJECT_ROOT / "scripts" / "send_campaign.py")


def running_sender() -> list[int]:
    try:
        out = subprocess.check_output(["pgrep", "-f", "scripts/send_campaign.py"], text=True)
    except subprocess.CalledProcessError:
        return []
    me = os.getpid()
    pids = []
    for ln in out.split():
        try:
            pid = int(ln)
        except ValueError:
            continue
        if pid != me:
            pids.append(pid)
    return pids


def wait_for_senders() -> None:
    while True:
        pids = running_sender()
        if not pids:
            return
        print(f"  waiting for send_campaign.py pid {pids}", flush=True)
        time.sleep(20)


def harvest_bounces() -> None:
    """Pull new bounces from the inbox into the block lists before a batch."""
    harvester = str(PROJECT_ROOT / "scripts" / "harvest_bounces.py")
    try:
        print("  harvesting bounces ...", flush=True)
        subprocess.run([PY, "-u", harvester, "--since-days", "7"],
                       cwd=str(PROJECT_ROOT), timeout=300)
    except Exception as e:  # never let a slow inbox block sending
        print(f"  harvest skipped: {type(e).__name__}: {e}", flush=True)


def run_batch(wave: int, limit: int, cap: int, pause: float) -> str:
    harvest_bounces()
    env = os.environ.copy()
    for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD",
              "IMAP_HOST", "IMAP_PORT", "IMAP_USERNAME", "IMAP_PASSWORD"):
        env.pop(k, None)
    cmd = [
        PY, "-u", SENDER,
        "--via", "gmail",
        "--wave", str(wave),
        "--limit", str(limit),
        "--daily-cap", str(cap),
        "--pause", str(pause),
        "--skip-free",
    ]
    print(f"\n  === wave {wave} batch limit={limit} cap={cap} pause={pause}s ===",
          flush=True)
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env, text=True)
    return str(proc.returncode)


def drain_wave(wave: int, limit: int, cap: int, pause: float, between: int) -> None:
    empty_hints = (
        "Nothing to send.",
        "not yet emailed this wave.",
    )
    while True:
        wait_for_senders()
        env = os.environ.copy()
        for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD",
                  "IMAP_HOST", "IMAP_PORT", "IMAP_USERNAME", "IMAP_PASSWORD"):
            env.pop(k, None)
        preview = subprocess.run(
            [PY, "-u", SENDER, "--via", "gmail", "--wave", str(wave),
             "--limit", str(limit), "--daily-cap", str(cap), "--pause", "0",
             "--skip-free", "--dry-run"],
            cwd=str(PROJECT_ROOT), env=env, text=True,
            capture_output=True,
        )
        out = (preview.stdout or "") + (preview.stderr or "")
        print(out, end="", flush=True)
        if "Nothing to send" in out or "would send 0 email" in out:
            print(f"  wave {wave} complete.", flush=True)
            return
        if "Daily cap reached" in out:
            print("  daily cap reached; waiting 30 minutes.", flush=True)
            time.sleep(30 * 60)
            continue
        run_batch(wave, limit, cap, pause)
        print(f"  pause {between}s before next batch.", flush=True)
        time.sleep(between)


def main() -> None:
    limit = int(os.getenv("GMAIL_BATCH", "40"))
    cap = int(os.getenv("GMAIL_DAILY_CAP", "650"))
    pause = float(os.getenv("GMAIL_PAUSE", "45"))
    between = int(os.getenv("GMAIL_BATCH_PAUSE", "600"))
    print(f"  Gmail loop: batch {limit}, daily cap {cap}, pause {pause}s, "
          f"between batches {between}s", flush=True)
    wait_for_senders()
    drain_wave(1, limit, cap, pause, between)
    print("  wave 1 complete. Waiting for a new email before wave 2.", flush=True)


if __name__ == "__main__":
    sys.exit(main() or 0)
