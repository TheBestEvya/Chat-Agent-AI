"""HTTP endpoints. For now only a health check; chat and dashboard endpoints come later."""

from fastapi import APIRouter

from app.db.database import connect

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict:
    """Is the app up and is the database seeded?"""
    conn = connect()
    try:
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("doctors", "patients", "schedule")
        }
        booked = conn.execute(
            "SELECT COUNT(*) FROM schedule WHERE status = 'booked'").fetchone()[0]
    finally:
        conn.close()
    return {"status": "ok", **counts, "booked_slots": booked}
