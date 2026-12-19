-- Clinic database. Safe to run more than once (IF NOT EXISTS).
-- Times: slot times are clinic-local 'YYYY-MM-DDTHH:MM'; created_at/updated_at are UTC ISO 8601.

-- ---------- Business data ----------

CREATE TABLE IF NOT EXISTS patients (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT NOT NULL,
    phone       TEXT NOT NULL UNIQUE,      -- digits only, e.g. 0501234567; identifies the patient
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS doctors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT NOT NULL UNIQUE,
    specialty   TEXT NOT NULL
);

-- One row = one slot of one doctor. Booking fills patient_id; cancelling empties it again.
CREATE TABLE IF NOT EXISTS schedule (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id   INTEGER NOT NULL REFERENCES doctors(id),
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'free' CHECK (status IN ('free', 'booked')),
    patient_id  INTEGER REFERENCES patients(id),
    updated_at  TEXT NOT NULL,
    UNIQUE (doctor_id, start_time),
    -- A free slot has no patient; a booked slot always has one.
    CHECK ((status = 'free'   AND patient_id IS NULL)
        OR (status = 'booked' AND patient_id IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_schedule_start   ON schedule (start_time);
CREATE INDEX IF NOT EXISTS idx_schedule_patient ON schedule (patient_id);

-- ---------- Logging (feeds the admin dashboard) ----------

-- One row per patient message = one "request".
CREATE TABLE IF NOT EXISTS interactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    message     TEXT NOT NULL,             -- the original request
    reply       TEXT,                      -- the agent's answer (filled in when it is ready)
    created_at  TEXT NOT NULL,
    -- What the model calls for this message used (filled in with the reply).
    -- New columns must also go in database.ADDED_COLUMNS, so older databases get them.
    model              TEXT,
    input_tokens       INTEGER,            -- all input tokens, cached ones included
    output_tokens      INTEGER,            -- thinking included
    cache_read_tokens  INTEGER,
    cache_write_tokens INTEGER,
    cost_usd           REAL                -- NULL when the model has no price in app/agent/usage.py
);

-- One row per action the agent ran for a request, written by code, not by the model.
CREATE TABLE IF NOT EXISTS action_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    interaction_id  INTEGER REFERENCES interactions(id),   -- NULL when run outside a chat (scripts)
    action_type     TEXT NOT NULL,          -- check_availability, schedule_appointment, ...
    status          TEXT NOT NULL CHECK (status IN ('success', 'failed', 'needs_info', 'error')),
    params_json     TEXT,                   -- what the agent sent to the tool
    result_json     TEXT,                   -- what the tool returned
    duration_ms     INTEGER,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_action_log_created ON action_log (created_at);
