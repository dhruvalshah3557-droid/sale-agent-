"""SQLite CRM for Colour Diam. Holds 100k+ trade prospects."""

from __future__ import annotations

import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "colourdiam_crm.db"

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS prospects (
    id INTEGER PRIMARY KEY,
    company_name TEXT NOT NULL,
    country TEXT DEFAULT '',
    city TEXT DEFAULT '',
    address TEXT DEFAULT '',
    website TEXT DEFAULT '',
    email TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    instagram TEXT DEFAULT '',
    linkedin TEXT DEFAULT '',
    person_name TEXT DEFAULT '',
    category TEXT DEFAULT '',
    profession TEXT DEFAULT '',
    designation TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    priority_band TEXT DEFAULT '',
    marketing_status TEXT DEFAULT 'not_contacted',
    source TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    discovered_at TEXT DEFAULT (datetime('now')),
    email_status TEXT DEFAULT 'unpublished',
    score INTEGER DEFAULT 0,
    score_reason TEXT DEFAULT '',
    qualified INTEGER DEFAULT 0,
    status TEXT DEFAULT 'new',
    notes TEXT DEFAULT '',
    follow_up TEXT DEFAULT '',
    last_contact_at TEXT DEFAULT '',
    name_key TEXT DEFAULT '',
    email_key TEXT DEFAULT '',
    UNIQUE(name_key, email_key)
);

CREATE INDEX IF NOT EXISTS idx_prospects_country ON prospects(country);
CREATE INDEX IF NOT EXISTS idx_prospects_city ON prospects(city);
CREATE INDEX IF NOT EXISTS idx_prospects_category ON prospects(category);
CREATE INDEX IF NOT EXISTS idx_prospects_score ON prospects(score DESC);
CREATE INDEX IF NOT EXISTS idx_prospects_email ON prospects(email);
CREATE INDEX IF NOT EXISTS idx_prospects_status ON prospects(status);
CREATE INDEX IF NOT EXISTS idx_prospects_qualified ON prospects(qualified);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER NOT NULL REFERENCES prospects(id),
    wave INTEGER DEFAULT 1,
    subject TEXT NOT NULL,
    body_html TEXT NOT NULL,
    body_text TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    compliance TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now')),
    reviewed_at TEXT DEFAULT '',
    UNIQUE(prospect_id, wave)
);

CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);

CREATE TABLE IF NOT EXISTS send_log (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER REFERENCES prospects(id),
    draft_id INTEGER REFERENCES drafts(id),
    email TEXT NOT NULL,
    company_name TEXT DEFAULT '',
    status TEXT NOT NULL,
    note TEXT DEFAULT '',
    sent_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS suppressions (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    reason TEXT DEFAULT 'unsubscribe',
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER NOT NULL REFERENCES prospects(id),
    body TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


_MIGRATIONS = {
    "profession": "TEXT DEFAULT ''",
    "designation": "TEXT DEFAULT ''",
    "industry": "TEXT DEFAULT ''",
    "priority_band": "TEXT DEFAULT ''",
    "marketing_status": "TEXT DEFAULT 'not_contacted'",
    "last_contact_at": "TEXT DEFAULT ''",
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after the first CRM release to older databases."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(prospects)")}
    for name, ddl in _MIGRATIONS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE prospects ADD COLUMN {name} {ddl}")
    conn.commit()


def connect(path: Path | None = None) -> sqlite3.Connection:
    db = path or DB_PATH
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn
