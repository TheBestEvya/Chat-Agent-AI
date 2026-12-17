"""Chat with the real agent in the terminal (uses your ANTHROPIC_API_KEY; each message costs a little).

Run from the project folder:
    python -m scripts.chat

It talks to the same agent the web page will use, and records every message and action in the
database just like /api/chat. Type 'quit' to stop, 'new' to start a new conversation.
"""

import io
import sys
import uuid

from app.agent.conversation import handle_message
from app.agent.graph import get_agent
from app.db.database import connect


def actions_for(interaction_id: int) -> list[str]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT action_type, status FROM action_log WHERE interaction_id = ? ORDER BY id",
            (interaction_id,)).fetchall()
    finally:
        conn.close()
    return [f"{row['action_type']} -> {row['status']}" for row in rows]


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Hebrew in the Windows terminal
    agent = get_agent()
    session_id = uuid.uuid4().hex
    print("Clinic agent. Type 'new' for a new conversation, 'quit' to stop.\n")
    while True:
        message = input("you> ").strip()
        if message.lower() in {"quit", "exit"}:
            break
        if message.lower() == "new":
            session_id = uuid.uuid4().hex
            print("-- new conversation --\n")
            continue
        if not message:
            continue

        interaction_id, reply = handle_message(agent, session_id, message)

        for action in actions_for(interaction_id):
            print(f"   [{action}]")
        print(f"agent> {reply}\n")


if __name__ == "__main__":
    main()
