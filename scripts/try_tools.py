"""Try the agent's tools by hand, without the LLM.

Run from the project folder:
    python -m scripts.try_tools

It reseeds data/clinic.db, then calls each tool the way the agent will, printing the result
the agent would get back, and finally the action_log rows the dashboard will show.
"""

import json

from app.agent import tools
from app.db.database import connect
from app.db.seed import seed

COHEN = "Dr. Noa Cohen"


def show(title: str, tool, args: dict) -> dict:
    print(f"\n{'=' * 78}\n{title}\n  {tool.name}({json.dumps(args, ensure_ascii=False)})\n")
    result = tool.invoke(args)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


def free_times(doctor: str, day: str) -> list[str]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT s.start_time FROM schedule s JOIN doctors d ON d.id = s.doctor_id "
            "WHERE d.full_name = ? AND s.status = 'free' AND date(s.start_time) = ? "
            "ORDER BY s.start_time", (doctor, day)).fetchall()
        return [row["start_time"] for row in rows]
    finally:
        conn.close()


def print_action_log() -> None:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT id, action_type, status, json_extract(result_json, '$.reason') AS reason,"
            " duration_ms FROM action_log ORDER BY id").fetchall()
    finally:
        conn.close()
    print(f"\n{'=' * 78}\naction_log (what the dashboard will show)\n")
    print(f"{'id':>3}  {'action':<22}{'status':<12}{'reason':<24}{'ms':>4}")
    for row in rows:
        print(f"{row['id']:>3}  {row['action_type']:<22}{row['status']:<12}"
              f"{row['reason'] or '':<24}{row['duration_ms']:>4}")


def main() -> None:
    demo = seed()
    day1, day2 = demo.next_day.isoformat(), demo.second_day.isoformat()
    cohen_free = free_times(COHEN, day1)
    peretz_free = free_times("Dr. Daniel Peretz", day2)

    print("\n\n######## check_availability (lookup) ########")
    show("1. When is Dr. Cohen free?", tools.check_availability,
         {"date": day1, "doctor_name": "Cohen"})

    print("\n\n######## schedule_appointment ########")
    show("2. A new patient books a free slot -> success, patient registered",
         tools.schedule_appointment,
         {"patient_name": "Noam Test", "phone": "050-777-7777",
          "doctor_name": "Cohen", "start_time": cohen_free[0]})
    show("3. Someone tries Dana's 10:00 -> slot_taken + alternatives",
         tools.schedule_appointment,
         {"patient_name": "Noam Test", "phone": "0507777777",
          "doctor_name": "Cohen", "start_time": f"{day1}T10:00"})
    show("4. The model calls before it has all details -> needs_info",
         tools.schedule_appointment, {"patient_name": "Noam Test", "doctor_name": "Cohen"})

    print("\n\n######## re_schedule_request ########")
    show("5. Dana moves her appointment -> success, old slot freed",
         tools.re_schedule_request,
         {"phone": "0501111111", "current_date": day1, "new_start_time": cohen_free[-1]})
    show("6. Yossi has two appointments that day -> which one?",
         tools.re_schedule_request,
         {"phone": "0502222222", "current_date": day2, "new_start_time": peretz_free[0]})
    show("7. Yossi says it's the Peretz one -> success",
         tools.re_schedule_request,
         {"phone": "0502222222", "current_date": day2, "new_start_time": peretz_free[0],
          "doctor_name": "Peretz"})
    show("8. Rina's appointment already happened -> refused",
         tools.re_schedule_request,
         {"phone": "0503333333", "current_date": demo.last_past_day.isoformat(),
          "new_start_time": f"{day2}T13:00"})
    show("9. Unknown phone number -> not found (same answer as a wrong date)",
         tools.re_schedule_request,
         {"phone": "0508888888", "current_date": day1, "new_start_time": cohen_free[-1]})

    print_action_log()
    print("\nThe database now holds these changes. Run `python -m app.db.seed` to reset it.")


if __name__ == "__main__":
    main()
