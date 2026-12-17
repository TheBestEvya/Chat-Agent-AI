# Clinic AI Agent

A chat agent for a health clinic with two business actions, scheduling an appointment and
rescheduling one (supported by an availability lookup), plus an admin dashboard that shows
every action the agent takes.

> Work in progress: this README is completed in the last step.

## Run it

Requires Python 3.10+.

```bash
python -m venv venv
venv\Scripts\activate            # Windows; on macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env           # macOS/Linux: cp .env.example .env
python -m app.db.seed            # creates data/clinic.db with demo data
uvicorn app.main:app --reload
```

Then open http://localhost:8000/api/health or the API docs at http://localhost:8000/docs.

Run the tests (each test uses its own temporary database):

```bash
python -m pytest
```

## Project structure

```
app/
  main.py                  FastAPI app
  config.py                settings from .env
  clock.py                 time zone and time format helpers
  models.py                Patient, Doctor, ScheduleSlot
  api/routes.py            HTTP endpoints
  agent/tools.py           the tools the agent calls (thin, logged wrappers)
  services/appointments.py clinic rules: availability, booking, rescheduling, alternatives
  services/patients.py     phone number rules, find or register a patient
  services/results.py      the result shape every action returns
  services/action_log.py   logs every action call (written by code, not the model)
  db/schema.sql            tables
  db/database.py           connection, transactions, table creation
  db/repository.py         all SQL queries
  db/seed.py               demo data
tests/                     business rules + logging, no LLM needed
```
