"""Time helpers.

Two conventions, used everywhere:
- Slot times (schedule.start_time / end_time) are clinic-local wall-clock time, 'YYYY-MM-DDTHH:MM',
  because that is how patients and doctors talk about appointments. Strings in this format sort
  correctly, so SQL can compare them directly.
- Record timestamps (created_at / updated_at) are UTC, ISO 8601 with a 'Z'. The browser shows
  them in the viewer's local time.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.config import settings

SLOT_FORMAT = "%Y-%m-%dT%H:%M"
CLINIC_TZ = ZoneInfo(settings.clinic_timezone)


def now_local() -> datetime:
    """Current clinic wall-clock time, without tzinfo (the same form as slot times)."""
    return datetime.now(CLINIC_TZ).replace(tzinfo=None)


def today_local() -> date:
    return now_local().date()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
