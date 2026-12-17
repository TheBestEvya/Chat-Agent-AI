"""Every test gets its own freshly seeded database in a temp folder; the real one is never touched."""

from datetime import date

import pytest

from app.config import settings
from app.db import seed as seed_module
from app.db.database import connect
from app.db.seed import DemoDates


@pytest.fixture
def demo(tmp_path, monkeypatch) -> DemoDates:
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.db")
    return seed_module.seed(verbose=False)


def query(sql: str, *args) -> list[dict]:
    conn = connect()
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def count(table: str) -> int:
    return query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]


def slot(doctor: str, start_time: str) -> dict:
    rows = query(
        "SELECT s.* FROM schedule s JOIN doctors d ON d.id = s.doctor_id "
        "WHERE d.full_name = ? AND s.start_time = ?", doctor, start_time)
    assert rows, f"test setup: {doctor} has no slot at {start_time}"
    return rows[0]


def first_free_time(doctor: str, day: date) -> str:
    """The first free start_time of this doctor on this day (the seed's random bookings vary)."""
    rows = query(
        "SELECT s.start_time FROM schedule s JOIN doctors d ON d.id = s.doctor_id "
        "WHERE d.full_name = ? AND s.status = 'free' AND date(s.start_time) = ? "
        "ORDER BY s.start_time LIMIT 1", doctor, day.isoformat())
    assert rows, f"test setup: {doctor} has no free slot on {day}"
    return rows[0]["start_time"]
