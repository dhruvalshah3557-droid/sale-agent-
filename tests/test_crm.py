"""Colour Diam CRM: scoring, greeting, approval-only drafts."""

from pathlib import Path

from fastapi.testclient import TestClient

from crm.db import connect
from crm.drafts import build, greeting_line
from crm.qualify import score_prospect
from crm.store import Crm


def test_score_priority_market_and_email():
    score, reason, category = score_prospect({
        "company_name": "Example Diamond Atelier",
        "country": "Hong Kong",
        "city": "Hong Kong",
        "website": "https://atelier.example.com",
        "email": "buyer@atelier.example.com",
    })
    assert 55 <= score <= 100
    assert "Hong Kong" in reason or "priority market" in reason
    assert "jewellery" in category or "diamond" in category


def test_chain_is_penalised():
    score, reason, _ = score_prospect({
        "company_name": "Tiffany & Co",
        "country": "United States",
        "email": "trade@tiffany.com",
    })
    assert "chain" in reason
    assert score < 80


def test_greeting_never_dear_there():
    assert greeting_line({"person_name": "Nora", "company_name": "Atelier Example",
                          "email": "nora@atelier.example.com"}) == "Dear Nora,"
    assert greeting_line({"person_name": "", "company_name": "Atelier Example",
                          "email": "info@atelier.example.com"}) == "Dear Atelier Example team,"
    assert greeting_line({"person_name": "", "company_name": "",
                          "email": ""}) == "Hello,"
    greet = greeting_line({"person_name": "", "company_name": "Studio",
                           "email": "info@studio.example.com"})
    assert "Dear there" not in greet
    assert "Dear Customer" not in greet


def test_draft_uses_approved_subject_and_site():
    d = build({
        "company_name": "Atelier Example",
        "person_name": "",
        "email": "info@atelier.example.com",
        "country": "United Kingdom",
    })
    assert d["subject"] == "Natural Fancy Colour Diamonds and Fine Jewellery"
    assert "Dear Atelier Example team," in d["body_text"]
    assert "https://www.colourdiam.com" in d["body_html"]
    assert "unsubscribe" in d["body_text"].lower()


def test_singapore_adv_subject():
    d = build({
        "company_name": "Example Jewels",
        "email": "trade@jewels.example.sg",
        "country": "Singapore",
    })
    assert d["subject"].startswith("<ADV>")


def test_approve_required_before_sent(tmp_path):
    conn = connect(tmp_path / "crm.db")
    crm = Crm(conn)
    conn.execute(
        """INSERT INTO prospects (company_name, email, country, score, qualified,
            email_status, name_key, email_key)
           VALUES ('Atelier Example','buyer@atelier.example.com','Hong Kong',70,1,
            'published','atelexample','buyer@atelier.example.com')"""
    )
    conn.commit()
    pid = conn.execute("SELECT id FROM prospects").fetchone()[0]
    draft = crm.create_draft(pid)
    assert draft["status"] == "pending"
    row = crm.get_draft(draft["id"])
    assert row["status"] == "pending"
    assert row["status"] != "sent"
    approved = crm.approve_draft(draft["id"])
    assert approved["status"] == "approved"
    still = crm.get_draft(draft["id"])
    assert still["status"] == "approved"


def test_api_does_not_send(tmp_path, monkeypatch):
    db = tmp_path / "crm.db"
    import crm.db as dbmod
    monkeypatch.setattr(dbmod, "DB_PATH", db)
    import crm.app as appmod
    appmod.crm = Crm(connect(db))
    client = TestClient(appmod.app)
    r = client.get("/health")
    assert r.json()["sending"] == "approval-only"
    r = client.get("/api/stats")
    assert r.json()["sending"] == "approval-only"
    assert "send" not in r.json() or r.json()["sent"] == 0
