"""Opening the SQLite database and creating its tables."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from app.config import settings

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Columns added to tables after their first version. CREATE TABLE IF NOT EXISTS leaves an
# existing table as it is, so init_db adds these to a database created before them.
ADDED_COLUMNS = {
    "interactions": {
        "model": "TEXT",
        "input_tokens": "INTEGER",
        "output_tokens": "INTEGER",
        "cache_read_tokens": "INTEGER",
        "cache_write_tokens": "INTEGER",
        "cost_usd": "REAL",
    },
}


def connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open a connection. Rows behave like dicts (row["full_name"]) and foreign keys are enforced."""
    path = db_path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite leaves this off unless asked, per connection
    return conn


@contextmanager
def transaction() -> Generator[sqlite3.Connection, None, None]:
    """Open a connection for one unit of work: commit if the block ends normally,
    roll back if it raises, and always close the connection."""
    conn = connect()
    try:
        with conn:  # sqlite3: commit on success, rollback on exception
            yield conn
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection) -> None:
    """Create any missing tables and columns. Existing tables and data are kept."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    for table, columns in ADDED_COLUMNS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, sql_type in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")
