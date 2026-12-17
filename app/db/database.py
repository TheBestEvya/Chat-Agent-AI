"""Opening the SQLite database and creating its tables."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from app.config import settings

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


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
    """Create any missing tables. Existing tables and data are kept."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
