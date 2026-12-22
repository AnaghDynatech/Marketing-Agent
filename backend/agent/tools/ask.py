"""ask_user: the Assistant asks 1-4 multiple-choice questions and the run pauses until the person answers.

The loop handles it (agent/loop.py): it saves a pending tool message, shows the question card, and ends the run with
status waiting_user; the answers complete that message and a new run continues from it.
"""
from __future__ import annotations

from agent.tools.registry import STR, obj, register

ASK_USER_SCHEMA = obj(
    {
        "questions": {
            "type": "array",
            "minItems": 1,
            "maxItems": 4,
            "items": obj(
                {
                    "question": {"type": "string", "description": "A complete question that makes sense on its own"},
                    "header": {"type": "string", "description": "A very short label (max 3 words)"},
                    "options": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 4,
                        "items": obj({"label": STR, "description": STR}, ["label", "description"]),
                    },
                    "multi_select": {"type": "boolean", "description": "Allow several options (default false)"},
                },
                ["question", "header", "options"],
            ),
        }
    },
    ["questions"],
)

register(
    "ask_user",
    "Ask the person 1-4 questions with 2-4 concrete options each and wait for the answers (they can also type their "
    "own answer). Use it when the request is unclear or could mean several things, when the data conflicts, or when "
    "you need a choice only they can make. Put your recommended option first. Ask everything you need in ONE call; "
    "never ask what you can look up with your other tools or what the notebook already answers.",
    ASK_USER_SCHEMA,
    label=lambda a: f"Asking {n} question(s)" if (n := len(a.get("questions") or [])) else "Asking questions",
)(None)
