"""/api/schedule and /api/doctors: the clinic's calendar for the admin."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.appointments import schedule_appointment
from tests.conftest import count, first_free_time

COHEN = "Dr. Noa Cohen"


@pytest.fixture
def client(demo):
    with TestClient(app) as client:
        yield client


def cohen_id(client) -> int:
    return next(d["id"] for d in client.get("/api/doctors").json() if d["full_name"] == COHEN)


def test_doctors(client):
    names = [d["full_name"] for d in client.get("/api/doctors").json()]
    assert len(names) == 4 and COHEN in names


def test_without_filters_every_slot_is_listed(client):
    assert len(client.get("/api/schedule").json()) == count("schedule")


def test_one_day_is_sorted_by_time_and_shows_who_is_booked(client, demo):
    rows = client.get("/api/schedule", params={"date": demo.next_day.isoformat()}).json()

    assert rows and all(r["start_time"].startswith(demo.next_day.isoformat()) for r in rows)
    assert [r["start_time"] for r in rows] == sorted(r["start_time"] for r in rows)
    dana = next(r for r in rows if r["doctor"] == COHEN and r["start_time"].endswith("T10:00"))
    assert dana == {**dana, "status": "booked", "patient_name": "Dana Levi",
                    "patient_phone": "0501111111", "specialty": "family medicine"}
    free = next(r for r in rows if r["status"] == "free")
    assert free["patient_name"] is None and free["patient_phone"] is None


def test_filters_combine(client, demo):
    rows = client.get("/api/schedule", params={
        "date": demo.next_day.isoformat(), "doctor_id": cohen_id(client), "status": "booked",
    }).json()

    assert rows and all(r["doctor"] == COHEN and r["status"] == "booked" for r in rows)


def test_a_booking_by_the_agent_shows_up(client, demo):
    start = first_free_time(COHEN, demo.next_day)
    schedule_appointment("Noam Test", "0507777777", "Cohen", start)

    rows = client.get("/api/schedule", params={"date": demo.next_day.isoformat(),
                                               "doctor_id": cohen_id(client)}).json()
    assert next(r for r in rows if r["start_time"] == start)["patient_name"] == "Noam Test"


def test_bad_filters_are_rejected(client):
    assert client.get("/api/schedule", params={"date": "next sunday"}).status_code == 422
    assert client.get("/api/schedule", params={"status": "cancelled"}).status_code == 422
