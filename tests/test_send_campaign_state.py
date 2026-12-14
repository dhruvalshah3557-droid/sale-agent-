"""send_campaign.load_state retries connection failures but not rejections."""

import csv

from scripts import send_campaign as sc


def _state(tmp_path, rows):
    path = tmp_path / "send_state.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=sc.STATE_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


def _row(email, status, note, ts="2026-12-14T00:00:00+00:00"):
    return {"timestamp": ts, "email": email, "company": "Example",
            "status": status, "note": note}


def test_unexpected_eof_is_transient():
    assert sc._is_transient_failure(
        "SMTPServerDisconnected: Unexpected EOF received email03 wave1")


def test_connection_lost_is_transient():
    assert sc._is_transient_failure(
        "SMTPServerDisconnected: Connection lost gmail wave1")


def test_timeouts_and_resets_are_transient():
    assert sc._is_transient_failure("TimeoutError: timed out gmail wave1")
    assert sc._is_transient_failure("ConnectionResetError: connection reset by peer")


def test_permanent_rejections_are_not_transient():
    assert not sc._is_transient_failure("SMTPRecipientsRefused: user unknown")
    assert not sc._is_transient_failure(
        "SMTPAuthenticationError: (525, '5.7.1 Unauthorized IP address')")
    assert not sc._is_transient_failure(
        "SMTPServerDisconnected: invalid recipient, address rejected")


def test_load_state_keeps_eof_failures_retryable(tmp_path):
    path = _state(tmp_path, [
        _row("eof@example.com", "failed",
             "SMTPServerDisconnected: Unexpected EOF received email03 wave1"),
        _row("lost@example.com", "failed",
             "SMTPServerDisconnected: Connection lost gmail wave1"),
        _row("bad@example.com", "failed",
             "SMTPRecipientsRefused: user unknown gmail wave1"),
    ])
    sent, attempted, _ = sc.load_state(path, wave=1)
    assert sent == set()
    assert attempted == {"bad@example.com"}


def test_load_state_still_counts_sent_and_per_day(tmp_path):
    path = _state(tmp_path, [
        _row("ok@example.com", "sent", "html brevo-api wave1"),
        _row("eof@example.com", "failed",
             "SMTPServerDisconnected: Unexpected EOF received gmail wave1"),
    ])
    sent, attempted, per_day = sc.load_state(path, wave=1)
    assert sent == {"ok@example.com"}
    assert attempted == set()
    assert per_day[("2026-12-14", "brevo")] == 1
