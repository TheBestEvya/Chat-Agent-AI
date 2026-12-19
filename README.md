# Clinic AI Agent

A chat agent for a health clinic with two business actions, scheduling an appointment and
rescheduling one (supported by an availability lookup), plus an admin dashboard that shows
every action the agent takes.

## Run it

Requires Python 3.10+.

```bash
python -m venv venv
venv\Scripts\activate            # Windows; on macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env           # macOS/Linux: cp .env.example .env, then set ANTHROPIC_API_KEY
python -m app.db.seed            # creates data/clinic.db with demo data
uvicorn app.main:app --reload
```

Then open http://localhost:8000 and put the two pages side by side:

- **Patient chat** (`/chat.html`): talk to the agent in Hebrew or English.
- **Admin dashboard** (`/admin.html`): metrics and every patient message with the actions the
  agent ran for it, refreshed every 30 seconds. Click a row to see the patient's message, the agent's reply and the raw tool
  input/output.
- **Schedule** (`/schedule.html`): every doctor's slots for a day, who is booked and what is
  free, filterable by doctor and status. A booking or move made in the chat shows up here.

The API docs are at http://localhost:8000/docs (`POST /api/chat`: leave `session_id` empty for
a new conversation, send it back to continue one).

Other ways to try it:

```bash
python -m scripts.chat           # chat with the agent in the terminal (uses the API key)
python -m scripts.try_one        # one tool call by hand, no LLM, no key needed
python -m scripts.try_tools      # nine tool scenarios by hand, no LLM, no key needed
```

### Switching the AI provider

The model is chosen in `.env`, through LangChain's `init_chat_model`. A provider that runs fine
on LangChain's defaults only needs its package and its `.env` lines (but see the limitation under
[Notes](#notes)):

```bash
pip install langchain-openai     # that provider's LangChain package
```
```ini
MODEL_PROVIDER=openai
MODEL_NAME=gpt-5
OPENAI_API_KEY=...
```

The default is Claude (`MODEL_PROVIDER=anthropic`). To use Gemini instead, set
`MODEL_PROVIDER=google_genai`, a Gemini `MODEL_NAME` and your key in `GOOGLE_AI_KEY` (see
`.env.example`). Provider-specific settings, such as
Claude's `MODEL_EFFORT` and output token limit, or Gemini's key in `GOOGLE_AI_KEY`, live in `PROVIDER_OPTIONS` in
`app/agent/graph.py`; other providers run with LangChain's defaults.

### Dashboard metrics

| Metric | Definition |
|---|---|
| Requests | patient messages received (`interactions` rows) |
| Completed actions | tool calls with status `success` |
| Failures | tool calls with status `failed` (a clinic rule said no) or `error` (a crash) |
| Waiting on patient | tool calls with status `needs_info` (a detail was missing or invalid) |

Every tool call is counted, including the `check_availability` lookup. The rows are written by
code around each tool, never by the model. A booking or rescheduling request with a missing detail
(e.g. no phone number) counts as `needs_info`: the agent is told to call the tool with what it has,
and the tool answers with the missing fields to ask for.

The activity table lists every patient message, including ones the agent answered without an
action, each with the actions it caused.

### Frontend

The pages are plain HTML + TypeScript (no framework). The compiled JavaScript in `static/js/` is
committed, so the app runs with Python alone. To change the pages, edit `frontend/src/*.ts` and
rebuild (Node 18+):

```bash
npm install
npm run build        # or: npm run watch
```

## Project structure

```
app/
  main.py                  FastAPI app
  config.py                settings from .env
  clock.py                 time zone and time format helpers
  models.py                Patient, Doctor, ScheduleSlot, ScheduleEntry, Stats, ActivityRow, ActionEntry
  api/routes.py            HTTP endpoints: /api/chat, /api/stats, /api/activity, /api/schedule,
                           /api/doctors, /api/health
  agent/graph.py           the LangGraph loop: agent node <-> tools node, memory per session
  agent/prompts.py         system prompt (rules, doctors, today's date)
  agent/conversation.py    one message end to end: record it, run the agent, record the reply
  agent/tools.py           the tools the agent calls (thin, logged wrappers)
  services/appointments.py clinic rules: availability, booking, rescheduling, alternatives
  services/patients.py     phone number rules, find or register a patient
  services/results.py      the result shape every action returns
  services/action_log.py   logs every action call (written by code, not the model)
  services/dashboard.py    what the admin pages show: metrics, activity, doctors, schedule
  db/schema.sql            tables
  db/database.py           connection, transactions, table creation
  db/repository.py         all SQL queries
  db/seed.py               demo data
frontend/src/              TypeScript: chat.ts, admin.ts, schedule.ts, api.ts, types.ts (mirrors models.py)
static/                    the pages FastAPI serves: index, chat, admin, schedule, style.css, js/ (built)
scripts/                   try the tools or chat with the agent from the terminal
```

## Notes

- **Choosing the model provider is not fully abstracted.** I didn't manage to make the
  provider an easy selection driven only by what's in `.env`. `MODEL_PROVIDER` and
  `MODEL_NAME` pick the model through `init_chat_model`, but each provider still needs its own
  handling in code: its own settings and API key variable go in `PROVIDER_OPTIONS` in
  `app/agent/graph.py`, and its LangChain package has to be installed. Only Claude
  (`anthropic`) and Gemini (`google_genai`) have that handling today; a cleaner model factory
  that builds any provider from `.env` alone is left as future work.
- **Built with Claude Code.** I used [Claude Code](https://claude.com/claude-code) to implement
  this project.
- **Time spent:** about 5 hours.
