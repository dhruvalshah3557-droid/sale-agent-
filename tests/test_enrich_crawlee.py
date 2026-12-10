"""Concurrent Crawlee enricher: URL building, extraction, CSV write-back."""

import csv

import scripts.enrich_crawlee as ec
from scripts.enrich_emails import HEADER


def test_build_contact_urls_from_recorded_site():
    urls = ec.build_contact_urls("acme.example.com", "Acme", guess=False)
    assert urls
    assert urls[0] == "https://acme.example.com"
    assert "https://acme.example.com/contact" in urls


def test_build_contact_urls_keeps_http_scheme():
    urls = ec.build_contact_urls("http://acme.example.com", "Acme", guess=False)
    assert urls[0] == "http://acme.example.com"


def test_build_contact_urls_guesses_only_when_asked():
    assert ec.build_contact_urls("", "Acme Jewels", guess=False) == []
    guessed = ec.build_contact_urls("", "Acme Jewels", guess=True)
    assert any("acme" in u for u in guessed)


def test_extract_email_prefers_same_domain():
    html = (
        '<a href="mailto:someone@gmail.com">x</a>'
        '<a href="mailto:info@acmejewels.com">y</a>'
    )
    assert ec.extract_email(html, "acmejewels.com") == "info@acmejewels.com"


def test_extract_email_empty_html():
    assert ec.extract_email("", "acmejewels.com") == ""


def test_run_writes_email_into_csv(tmp_path, monkeypatch):
    csv_path = tmp_path / "prospects.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerow(["1", "", "Acme Jewels", "UK", "London", "", "",
                    "+44", "", "https://acme.example.com"])
        w.writerow(["2", "", "No Site Co", "UK", "London", "", "", "", "", ""])

    def fake_crawl(tasks, concurrency):
        out = {}
        for t in tasks:
            if t["company"] == "Acme Jewels":
                out[t["idx"]] = "info@acme.example.com"
        return out

    monkeypatch.setattr(ec, "_crawl_sync", fake_crawl)
    result = ec.run(csv_path, None, limit=0, concurrency=4, guess=False, dry_run=False)
    assert result["found"] == 1
    assert result["written"] is True

    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    email_col = HEADER.index("email address")
    assert rows[1][email_col] == "info@acme.example.com"
    assert rows[2][email_col] == ""


def test_run_dry_run_does_not_write(tmp_path, monkeypatch):
    csv_path = tmp_path / "prospects.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerow(["1", "", "Acme Jewels", "UK", "London", "", "",
                    "+44", "", "https://acme.example.com"])
    original = csv_path.read_text(encoding="utf-8")

    monkeypatch.setattr(
        ec, "_crawl_sync",
        lambda tasks, concurrency: {tasks[0]["idx"]: "info@acme.example.com"},
    )
    result = ec.run(csv_path, None, limit=0, concurrency=4, guess=False, dry_run=True)
    assert result["found"] == 1
    assert result["written"] is False
    assert csv_path.read_text(encoding="utf-8") == original
