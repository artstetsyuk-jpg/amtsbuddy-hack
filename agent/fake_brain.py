"""Offline replies when XAI_API_KEY is missing. Nothing here sends or books."""

from agent import storage

NOT_BOOKED_YET = "👉 Not booked yet – press ✅ Book it"


def run_agent(user_message=None, event=None, channel="web", max_steps=8):
    """Same shape as agent.brain.run_agent, using only saved demo data."""
    text = (user_message or event or "").strip()
    reply, actions = _reply_for(text)
    if user_message:
        storage.append_message({
            "role": "user",
            "content": user_message,
            "channel": channel,
        })
    elif event:
        storage.append_message({"role": "user", "content": event, "channel": channel})
    storage.append_message({
        "role": "assistant",
        "content": reply,
        "channel": channel,
        "actions": actions,
    })
    for action in actions:
        storage.append_activity({"text": action, "tool": "demo"})
    return {"reply": reply, "actions": actions, "confirmations": [], "demo": True}


def _reply_for(text):
    lowered = text.lower()
    profile = storage.get_profile() or {}
    steps = storage.get_plan().get("steps") or []
    letters = storage.list_letters()
    actions = ["Read the saved plan and letters"]

    if not text:
        return "Say what you need, or upload a letter.", actions

    if any(word in lowered for word in ("book", "appointment", "termin", "id austria")):
        actions.append("Stopped before booking")
        return (
            "I can line up an ID Austria visit at a Vienna police station, "
            "but I will not take a slot from here. "
            + NOT_BOOKED_YET
        ), actions

    if any(word in lowered for word in ("send", "email", "e-mail", "mail")):
        actions.append("Did not send an email")
        letter = letters[-1] if letters else None
        emails = (letter or {}).get("reply_emails") or []
        if emails:
            listed = ", ".join(emails)
            return (
                "A reply could go to " + listed + " because that address is in the letter. "
                "Nothing was sent. It waits for your button."
            ), actions
        return (
            "Nothing was sent. No email address is printed in the letter I have, "
            "so the To line stays empty."
        ), actions

    if letters and any(word in lowered for word in ("letter", "ma 35", "ma35", "deadline", "frist")):
        actions.append("Opened the latest letter")
        return _letter_reply(letters[-1]), actions

    if steps and any(word in lowered for word in ("plan", "step", "left", "todo", "to do", "permit", "meldezettel", "insurance", "bank", "tuition")):
        actions.append("Listed the open steps")
        return _plan_reply(profile, steps), actions

    if not steps and not letters:
        actions.append("No demo person is loaded yet")
        return (
            "This is demo data, and the plan is still empty. "
            "Press Reset demo to load Olena Kovalenko's sample papers, "
            "or upload a photo or PDF. Nothing is sent or booked."
        ), actions

    who = _who(profile)
    return (
        who + " I am using demo data, so I only repeat what is already saved. "
        "Upload a letter when you have one. Nothing is sent or booked."
    ), actions


def _who(profile):
    name = " ".join(
        part for part in (profile.get("first_name"), profile.get("last_name")) if part
    )
    if name:
        return "This file is for " + name + "."
    return "No person is loaded yet."


def _plan_reply(profile, steps):
    lines = [_who(profile), "Plan:"]
    for step in steps:
        title = step.get("title") or step.get("id") or "Step"
        status = step.get("status") or "open"
        deadline = step.get("deadline")
        line = "- " + title + " (" + status + ")"
        if deadline:
            line += ", deadline " + str(deadline)
        missing = step.get("documents_missing") or []
        if missing and status != "done":
            line += ". Still missing: " + ", ".join(missing)
        lines.append(line)
    lines.append("Nothing was sent and nothing was booked.")
    return "\n".join(lines)


def _letter_reply(letter):
    lines = []
    sender = letter.get("sender") or "The office"
    lines.append(sender + " wrote to this file.")
    if letter.get("reference_number"):
        lines.append("Reference: " + str(letter["reference_number"]) + ".")
    if letter.get("deadline"):
        lines.append("Deadline written in the letter: " + str(letter["deadline"]) + ".")
    else:
        lines.append("No deadline is written in the letter.")
    wanted = letter.get("what_they_want") or letter.get("summary") or ""
    if wanted:
        lines.append(wanted)
    missing = letter.get("required_documents") or []
    if missing:
        lines.append("Documents named in the letter: " + ", ".join(missing) + ".")
    emails = letter.get("reply_emails") or []
    if emails:
        lines.append("Reply address from the letter: " + ", ".join(emails) + ".")
    else:
        lines.append("No email address is printed in the letter.")
    lines.append("Nothing was sent and nothing was booked.")
    return "\n".join(lines)
