"""Tools the agent can call. Two for now: read the plan, and save a note."""

from agent import storage

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_plan",
            "description": "Read the person's current plan, including every step and its status.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "note",
            "description": "Remember a short fact or decision for this person.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The note to save."},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
]


def get_plan():
    return storage.get_plan()


def note(text):
    return {"noted": text}


def run_tool(name, args):
    args = args or {}
    if name == "get_plan":
        return get_plan()
    if name == "note":
        return note(args.get("text") or "")
    return {"error": f"unknown tool: {name}"}
