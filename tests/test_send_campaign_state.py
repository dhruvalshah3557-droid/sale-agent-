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


def test_diversify_professions_round_robins_inside_a_band():
    queue = [
        {"email": "a@a.com", "priority": 0, "score": 90,
         "profession": "medical professional", "company": "A"},
        {"email": "b@b.com", "priority": 0, "score": 89,
         "profession": "medical professional", "company": "B"},
        {"email": "c@c.com", "priority": 0, "score": 88,
         "profession": "medical professional", "company": "C"},
        {"email": "d@d.com", "priority": 0, "score": 87,
         "profession": "law firm", "company": "D"},
        {"email": "e@e.com", "priority": 0, "score": 86,
         "profession": "law firm", "company": "E"},
        {"email": "f@f.com", "priority": 3, "score": 99,
         "profession": "medical professional", "company": "F"},
    ]
    out = sc.diversify_professions(queue, per_profession=2)
    assert [c["email"] for c in out] == [
        "a@a.com", "b@b.com", "d@d.com", "e@e.com", "c@c.com", "f@f.com",
    ]


def test_diversify_keeps_single_profession_order():
    queue = [
        {"email": "a@a.com", "priority": 0, "score": 90, "profession": "law firm"},
        {"email": "b@b.com", "priority": 0, "score": 80, "profession": "law firm"},
    ]
    assert [c["email"] for c in sc.diversify_professions(queue)] == [
        "a@a.com", "b@b.com",
    ]
