"""Run ONE tool call by hand, without the LLM.

Run from the project folder:
    python -m scripts.try_one

Scenario: a new patient asks for Dr. Cohen at 10:00 on the next working day, but Dana
already has that slot -> the tool refuses with "slot_taken" and offers 3 alternatives.
Change ARGS (or the tool) to try something else.
"""

import json

from app.agent import tools
from app.db.seed import seed

demo = seed(verbose=False)  # fresh demo data, so the scenario always starts the same way

TOOL = tools.schedule_appointment
ARGS = {
    "patient_name": "Noam Test",
    "phone": "050-777-7777",
    "doctor_name": "Cohen",
    "start_time": f"{demo.next_day.isoformat()}T10:00",  # Dana's slot
}

print(f"Calling {TOOL.name} with:")
print(json.dumps(ARGS, indent=2, ensure_ascii=False))

result = TOOL.invoke(ARGS)  # exactly what the agent will do when the model picks this tool

print("\nThe agent gets back:")
print(json.dumps(result, indent=2, ensure_ascii=False))
