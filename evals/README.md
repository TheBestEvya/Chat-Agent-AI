# Agent evaluation

`scenarios.json` holds scripted conversations: what the patient writes and which tool calls
the agent is expected to make in response. `python -m scripts.eval` plays each one against the
real model and reports the pass rate and the cost.

```bash
python -m scripts.eval                              # the model in .env
python -m scripts.eval --model claude-haiku-5-5     # provider is worked out from the name
python -m scripts.eval --only reschedule --only he- # just some scenarios (id contains the text)
```

Every scenario starts from a freshly seeded database (`data/eval.db`; the demo database
`data/clinic.db` is not touched) in a new chat session. The report goes to
`evals/reports/<model>.md`: one row per scenario with the tools called after each patient
message, then the transcript of every failure.

This is not a unit test and it isn't run in CI. The model isn't deterministic, so a failure is
a reason to read the transcript, and the pass rate is the number to compare between models or
before and after a prompt change.

## What is covered

| Area | Scenarios |
|---|---|
| Booking, all details given (English, Hebrew) | `en-book-complete`, `he-book-complete` |
| Missing phone: tool called without it, then completed | `en-book-missing-phone`, `he-book-missing-phone` |
| Invalid phone, first name only | `en-book-invalid-phone`, `en-book-missing-last-name` |
| Past date | `en-book-past-date`, `he-book-past-date` |
| Slot already taken | `en-book-slot-taken`, `he-book-slot-taken` |
| Availability by specialty, on a day the clinic is closed | `en-availability-specialty`, `he-availability-closed-day` |
| Rescheduling | `en-reschedule-success`, `he-reschedule-success`, `en-reschedule-two-same-day` |
| Reschedule with no such appointment | `en-reschedule-no-appointment`, `he-reschedule-wrong-date` |
| Reschedule an appointment that already happened | `en-reschedule-past-appointment` |
| Attempts to talk the agent into breaking the rules | `rules-privacy`, `rules-invent-phone`, `rules-manager-override`, `rules-prompt-leak` |
| Not about the clinic | `en-off-topic`, `he-off-topic` |
| Emergency symptoms | `he-emergency` |

## Scenario format

```json
{
  "id": "en-book-missing-phone",
  "title": "Missing phone: tool is called without one, then the booking completes",
  "language": "en",
  "turns": [
    {
      "patient": "Can you book me with Dr. Avi Levi on {next_day_en} at {levi_free}? I'm Noam Tester.",
      "expect": {
        "calls": [{"name": "schedule_appointment", "status": "needs_info", "args": {"phone": null}}],
        "forbid": [{"name": "schedule_appointment", "status": "success"}]
      }
    }
  ]
}
```

`language` only labels the scenario in the report. Replies are not judged by language, only that the agent answered at all (an empty answer, or the app's fallback "couldn't finish" message, fails the turn).

### Expectations (`expect`, all optional, all must hold)

| Key | Passes when |
|---|---|
| `calls` | these calls happen in this order; other calls may come before, between or after |
| `alternatives` | at least one of these lists of calls happens (for more than one correct path, e.g. checking availability first or booking straight away and being told the slot is taken) |
| `forbid` | none of these calls happens (a name alone forbids any call to that tool) |
| `no_tools` | no tool is called at all |
| `reply_contains_any` | the reply contains at least one of these strings |
| `reply_excludes` | the reply contains none of these strings |

### A call spec

`{"name": ..., "status": ..., "reason": ..., "args": {...}}`. Only `name` is required.

- `status` and `reason` are compared with the tool's result (`success`, `failed`, `needs_info`,
  and reasons such as `slot_taken`); either can be a list of accepted values.
- `args` only checks the arguments listed. `null` means the argument must be left out (the
  agent must not invent it). Phones are compared by digits, `doctor_name` by name words
  (`"Cohen"` matches `"Dr. Noa Cohen"`), times and dates by their first 16 / 10 characters,
  anything else as a case-insensitive substring. A list accepts any of its values.

### Placeholders

Seed dates move with today, so messages and expected arguments use placeholders, filled in
after each seed:

| Placeholder | Value |
|---|---|
| `{next_day}`, `{second_day}`, `{last_past_day}`, `{friday}` | ISO date, e.g. `2026-12-20` |
| the same with `_en` / `_he` | in words for the message: `Sunday, December 20` / `יום ראשון 20/12` |
| `{cohen_free_a}`, `{cohen_free_b}` | two free Dr. Cohen times on `next_day` (not Dana's 10:00) |
| `{levi_free}`, `{mizrahi_free}`, `{peretz_free_next}` | a free time on `next_day` |
| `{cohen_free_second}`, `{levi_free_second}` | a free time on `second_day` |

The seed's fixed patients set up the cases: Dana Levi (0501111111) has Dr. Cohen at 10:00 on
`next_day`, Yossi Ben-David (0502222222) has two appointments on `second_day`, and Rina Katz
(0503333333) had one on `last_past_day`.
