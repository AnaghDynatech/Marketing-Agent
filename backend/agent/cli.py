"""Try the Assistant from the command line (one real turn, printed step by step with its token counts).

    cd backend
    python -m agent.cli "Which topics did we cover in the last two weeks?"
    python -m agent.cli --chat 12 "And which of them became posts?"     # carry on in an existing chat
    python -m agent.cli --email someone@company.com "..."               # as another person (default: the first Admin)

It writes to the database like the Assistant page does: the chat appears on that person's Assistant page. Needs the
Assistant's tables (python -m scripts.create_agent_tables).
"""
from __future__ import annotations

import argparse
import json
import sys

from agent import store
from agent.loop import Person
from agent.runs import RunHandle
from agent.turns import TurnError, begin_turn, start_run
from app.db.models import AgentConversation, User


def _person(email: str | None) -> Person:
    with store.get_session() as s:
        q = s.query(User)
        user = q.filter(User.email == email).one_or_none() if email else q.filter(User.role == "admin").order_by(User.id).first()
        if user is None:
            sys.exit(f"No user {'with that email' if email else 'with the Admin role'} found.")
        return Person(id=user.id, name=user.name, role=user.role, email=user.email or "")


def _chat(person: Person, chat_id: int | None, text: str) -> int:
    with store.get_session() as s:
        if chat_id is not None:
            conv = s.get(AgentConversation, chat_id)
            if conv is None or conv.user_id != person.id:
                sys.exit(f"Chat {chat_id} is not one of {person.name}'s chats.")
            return conv.id
        conv = AgentConversation(user_id=person.id, title="New chat")
        s.add(conv)
        s.flush()
        return conv.id


def _print(event: dict) -> None:
    t = event.get("type")
    if t == "text_delta":
        print(event["text"], end="", flush=True)
    elif t == "message_started":
        print(f"\n--- step {event['key'].split('s')[-1]} ---")
    elif t == "message_completed":
        u = event.get("usage") or {}
        if u:
            print(f"\n[model: {u.get('input_tokens', 0)} in ({u.get('cached_tokens', 0)} cached), {u.get('output_tokens', 0)} out]")
    elif t == "tool_call":
        print(f"\n> {event['label']}")
    elif t == "tool_result":
        print(f"  {'ok' if event['ok'] else 'ERROR'}: {event['summary']}")
    elif t == "questions":
        print("\n? The Assistant asks:")
        for q in event["questions"]:
            print(f"  {q['question']}")
            for o in q["options"]:
                print(f"    - {o['label']}: {o['description']}")
        print(f"  (answer on the Assistant page, or: python -m agent.cli --chat <id> \"<your answer>\")")
    elif t in ("notice", "error"):
        print(f"\n[{t}] {event['message']}")
    elif t == "title":
        print(f"\n[chat title] {event['title']}")
    elif t == "run_completed":
        print(f"\n=== {event['status']} · {json.dumps(event['usage'])}")


def _follow(handle: RunHandle) -> None:
    seen = 0
    while True:
        handle.wait(seen, timeout=1.0)
        events, done = handle.events_after(seen)
        for ev in events:
            _print(ev)
        seen += len(events)
        if done and not events:
            break
    handle.join(5)


def main() -> None:
    parser = argparse.ArgumentParser(description="One Assistant turn from the command line.")
    parser.add_argument("text", help="what to ask")
    parser.add_argument("--email", help="whose chat (default: the first Admin)")
    parser.add_argument("--chat", type=int, help="carry on in this chat id")
    args = parser.parse_args()

    person = _person(args.email)
    chat_id = _chat(person, args.chat, args.text)
    print(f"Chat {chat_id} · as {person.name} ({person.role})")
    try:
        turn = begin_turn(chat_id, person, text=args.text)
        handle = start_run(turn, person)
    except TurnError as e:
        sys.exit(e.message)
    print(f"Run {turn.run_id}")
    try:
        _follow(handle)
    except KeyboardInterrupt:
        handle.cancelled = True
        print("\nStopping…")
        _follow(handle)


if __name__ == "__main__":
    main()
