"""Tests for the Google Sheet sync helper (scripts/sheet_sync.py).

The network paths (auth, Sheets API) are not exercised here; only the pure
dedupe/renumber logic that decides what to append.
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sheet_sync.py"


@pytest.fixture(scope="module")
def sheet_sync():
    spec = importlib.util.spec_from_file_location("sheet_sync", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TRADE_HEADER = ["sr no", "person name", "company name", "country", "city",
                "address", "email address", "contact number", "instagram",
                "website"]
CONSUMER_HEADER = ["sr no", "person name", "country", "city", "email address",
                   "contact number", "instagram", "source", "interested in",
                   "budget band", "consent", "status", "notes"]


def trade(no, company, email="", country="Hong Kong", city="Hong Kong"):
    return [str(no), "", company, country, city, "addr", email, "", "", ""]


def consumer(no, name, email="", country="United States", city="New York"):
    return [str(no), name, country, city, email, "", "", "Website", "Pink oval",
            "10000-20000", "Yes", "New", ""]


def test_empty_sheet_adds_all_and_numbers_from_one(sheet_sync):
    new = [trade(1, "Alpha"), trade(2, "Beta")]
    out = sheet_sync.plan_append([], new, TRADE_HEADER)
    assert [r[0] for r in out] == ["1", "2"]
    assert [r[2] for r in out] == ["Alpha", "Beta"]


def test_existing_header_only_numbers_from_one(sheet_sync):
    out = sheet_sync.plan_append([TRADE_HEADER], [trade(1, "Alpha")], TRADE_HEADER)
    assert out[0][0] == "1"
    assert out[0][2] == "Alpha"


def test_skips_company_already_present_case_insensitive(sheet_sync):
    existing = [TRADE_HEADER, trade(1, "Alpha")]
    out = sheet_sync.plan_append(existing, [trade(1, "alpha"), trade(2, "Beta")],
                                  TRADE_HEADER)
    assert [r[2] for r in out] == ["Beta"]
    assert out[0][0] == "2"  # continues from highest sr no


def test_skips_by_email_when_company_differs(sheet_sync):
    existing = [TRADE_HEADER, trade(1, "Alpha", email="a@example.com")]
    out = sheet_sync.plan_append(
        existing, [trade(1, "Alpha Renamed", email="A@Example.com")], TRADE_HEADER)
    assert out == []


def test_blank_email_does_not_match_other_blanks(sheet_sync):
    existing = [TRADE_HEADER, trade(1, "Alpha", email="")]
    out = sheet_sync.plan_append(existing, [trade(1, "Beta", email="")], TRADE_HEADER)
    assert [r[2] for r in out] == ["Beta"]


def test_duplicate_within_new_rows_added_once(sheet_sync):
    new = [trade(1, "Alpha"), trade(2, "Alpha"), trade(3, "Beta")]
    out = sheet_sync.plan_append([TRADE_HEADER], new, TRADE_HEADER)
    assert [r[2] for r in out] == ["Alpha", "Beta"]


def test_nothing_new_returns_empty(sheet_sync):
    existing = [TRADE_HEADER, trade(1, "Alpha"), trade(2, "Beta")]
    out = sheet_sync.plan_append(existing, [trade(1, "Alpha"), trade(2, "Beta")],
                                  TRADE_HEADER)
    assert out == []


def test_consumer_sheet_dedupes_by_email_without_company_column(sheet_sync):
    existing = [CONSUMER_HEADER, consumer(1, "Sam", email="sam@example.com")]
    new = [consumer(1, "Sam", email="SAM@example.com"),
           consumer(2, "Alex", email="alex@example.com")]
    out = sheet_sync.plan_append(existing, new, CONSUMER_HEADER)
    assert [r[1] for r in out] == ["Alex"]
    assert out[0][0] == "2"


def test_read_csv_returns_header_and_pads_short_rows(sheet_sync, tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("sr no,person name,email address\n1,Sam,sam@example.com\n2,Alex\n",
                 encoding="utf-8")
    header, rows = sheet_sync.read_csv(p)
    assert header == ["sr no", "person name", "email address"]
    assert rows[1] == ["2", "Alex", ""]  # padded to header width
