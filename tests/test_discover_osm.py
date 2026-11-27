"""Tests for the OSM discovery helper (scripts/discover_osm.py).

Network calls are not exercised; only the pure filtering and dedupe logic.
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "discover_osm.py"


@pytest.fixture(scope="module")
def discover():
    spec = importlib.util.spec_from_file_location("discover_osm", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_core_name_strips_generic_trade_words(discover):
    assert discover.core_name("Mariane Jewellery") == "mariane"
    assert discover.core_name("Mariane's Watch and Jewelry") == "marianes"
    assert discover.core_name("Alpha Fine Jewellery Ltd") == "alpha"


def test_phone_key_keeps_last_eight_digits(discover):
    assert discover.phone_key("+852 9542 0034") == "95420034"
    assert discover.phone_key("(212) 555-1234") == "25551234"


def test_is_chain_matches_known_brands(discover):
    assert discover.is_chain("Chow Tai Fook")
    assert discover.is_chain("BlueStone")
    assert discover.is_chain("H. Stern")
    assert not discover.is_chain("Valentina Fine Jewellery")


def test_is_chain_matches_junk(discover):
    assert discover.is_chain("Jenny's Engraving & Co.")
    assert discover.is_chain("J&D Costume Jewelry")


def test_is_jeweller_keeps_jewelry_shop_tag(discover):
    assert discover.is_jeweller("Anything", {"shop": "jewelry"})
    assert discover.is_jeweller("Diamond Experts", {"shop": "watches"})
    assert not discover.is_jeweller("Garmin", {"shop": "watches"})


def test_too_similar_catches_near_duplicates(discover):
    seen = {"mariane"}
    assert discover.too_similar("marianes", seen)
    assert not discover.too_similar("valentina", seen)


def test_load_existing_reads_nine_column_layout(discover, tmp_path):
    csv_path = tmp_path / "p.csv"
    csv_path.write_text(
        "sr no,person name,company name,country,city,address,email address,"
        "contact number,instagram\n"
        "1,,Alpha,Singapore,Singapore,addr,a@example.com,+65 1111 2222,alphaig\n",
        encoding="utf-8",
    )
    rows, names, emails, phones = discover.load_existing(csv_path)
    assert len(rows) == 2
    assert "alpha" in names
    assert "a@example.com" in emails
    assert "11112222" in phones


def test_append_rows_renumbers_and_writes_header(discover, tmp_path):
    csv_path = tmp_path / "p.csv"
    rows = [["", "", "Alpha", "Singapore", "Singapore", "addr", "", "", ""],
            ["", "", "Beta", "Singapore", "Singapore", "addr", "", "", ""]]
    next_no = discover.append_rows(csv_path, rows, next_no=1)
    assert next_no == 3
    text = csv_path.read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith("sr no,person name,company name")
    assert "1,,Alpha,Singapore,Singapore,addr,,," in text
    assert "2,,Beta,Singapore,Singapore,addr,,," in text
