import os
import sqlite3
from pathlib import Path

DB_PATH = Path(os.environ.get("RANKLE_DB_PATH", Path(__file__).parent.parent / "rankle.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    display_template TEXT NOT NULL,
    scoring_mode TEXT NOT NULL DEFAULT 'binary' CHECK(scoring_mode IN ('binary', 'granular')),
    template_format TEXT NOT NULL DEFAULT 'markdown' CHECK(template_format IN ('html', 'markdown')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    data JSON NOT NULL,
    mu REAL NOT NULL DEFAULT 25.0,
    sigma REAL NOT NULL DEFAULT 8.333,
    matchup_count INTEGER NOT NULL DEFAULT 0,
    excluded INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS matchups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    item_a_id INTEGER NOT NULL REFERENCES items(id),
    item_b_id INTEGER NOT NULL REFERENCES items(id),
    outcome REAL NOT NULL,
    mu_a_before REAL NOT NULL,
    mu_a_after REAL NOT NULL,
    mu_b_before REAL NOT NULL,
    mu_b_after REAL NOT NULL,
    sigma_a_before REAL NOT NULL,
    sigma_a_after REAL NOT NULL,
    sigma_b_before REAL NOT NULL,
    sigma_b_after REAL NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_items_tournament ON items(tournament_id);
CREATE INDEX IF NOT EXISTS idx_matchups_tournament ON matchups(tournament_id);
CREATE INDEX IF NOT EXISTS idx_matchups_items ON matchups(item_a_id, item_b_id);
"""


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    # migrate: add template_format if missing (for existing DBs)
    t_cols = [row[1] for row in conn.execute("PRAGMA table_info(tournaments)").fetchall()]
    if "template_format" not in t_cols:
        conn.execute("ALTER TABLE tournaments ADD COLUMN template_format TEXT NOT NULL DEFAULT 'html'")
    # migrate: add excluded flag to items
    i_cols = [row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()]
    if "excluded" not in i_cols:
        conn.execute("ALTER TABLE items ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0")
    conn.close()
