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


HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram"]


def row(no, company, country="Hong Kong", city="Hong Kong", email="",
        phone="", instagram=""):
    return [str(no), "", company, country, city, "addr", email, phone, instagram]


def test_empty_sheet_adds_all_and_numbers_from_one(sheet_sync):
    new = [row(1, "Alpha"), row(2, "Beta")]
    out = sheet_sync.plan_append([], new)
    assert [r[0] for r in out] == ["1", "2"]
    assert [r[2] for r in out] == ["Alpha", "Beta"]


def test_existing_header_only_numbers_from_one(sheet_sync):
    out = sheet_sync.plan_append([HEADER], [row(1, "Alpha")])
    assert out == [["1", "", "Alpha", "Hong Kong", "Hong Kong", "addr", "", "", ""]]


def test_skips_company_already_present_case_insensitive(sheet_sync):
    existing = [HEADER, row(1, "Alpha")]
    out = sheet_sync.plan_append(existing, [row(1, "alpha"), row(2, "Beta")])
    assert [r[2] for r in out] == ["Beta"]
    assert out[0][0] == "2"  # continues from len(existing)


def test_skips_by_email_when_company_differs(sheet_sync):
    existing = [HEADER, row(1, "Alpha", email="a@example.com")]
    out = sheet_sync.plan_append(
        existing, [row(1, "Alpha Renamed", email="A@Example.com")])
    assert out == []


def test_blank_email_does_not_match_other_blanks(sheet_sync):
    existing = [HEADER, row(1, "Alpha", email="")]
    out = sheet_sync.plan_append(existing, [row(1, "Beta", email="")])
    assert [r[2] for r in out] == ["Beta"]


def test_duplicate_within_new_rows_added_once(sheet_sync):
    new = [row(1, "Alpha"), row(2, "Alpha"), row(3, "Beta")]
    out = sheet_sync.plan_append([HEADER], new)
    assert [r[2] for r in out] == ["Alpha", "Beta"]


def test_nothing_new_returns_empty(sheet_sync):
    existing = [HEADER, row(1, "Alpha"), row(2, "Beta")]
    out = sheet_sync.plan_append(existing, [row(1, "Alpha"), row(2, "Beta")])
    assert out == []


def test_header_has_nine_columns_with_city(sheet_sync):
    assert sheet_sync.HEADER == HEADER
    assert sheet_sync.COL_COMPANY == 2
    assert sheet_sync.COL_EMAIL == 6
    assert sheet_sync.COL_PHONE == 7
