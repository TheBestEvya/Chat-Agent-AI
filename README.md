# Clinic AI Agent

A chat agent for a health clinic (check availability, schedule, reschedule and cancel
appointments) plus an admin dashboard that shows every action the agent takes.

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

## Project structure

```
app/
  main.py            FastAPI app
  config.py          settings from .env
  clock.py           time zone and time format helpers
  models.py          Patient, Doctor, ScheduleSlot
  api/routes.py      HTTP endpoints
  db/schema.sql      tables
  db/database.py     connection + table creation
  db/seed.py         demo data
```
