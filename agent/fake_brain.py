"""Offline replies when XAI_API_KEY is missing. Nothing here sends or books."""

from agent import knowledge
from agent import storage

_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_LABELS = {
    "health_insurance": "health insurance",
    "rental_contract": "the rental contract",
    "enrolment_confirmation": "the enrolment confirmation",
    "study_success": "proof of 16 ECTS",
    "financial_proof": "bank statements from the last 3 months",
    "passport": "your passport",
    "residence_permit": "the residence permit",
    "photo": "a passport photo",
    "meldezettel": "the registration confirmation",
    "meldezettel_form": "the registration form",
}
_SHORT = {
    "residence_permit_renewal": "the residence permit",
    "bank_account": "a bank account",
    "tuition_fee": "the tuition fee",
    "meldezettel": "address registration",
    "health_insurance": "health insurance",
    "eu_registration": "EU registration",
    "id_austria": "ID Austria",
}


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
        storage.append_message({
            "role": "user",
            "content": event,
            "channel": channel,
            "event": True,
        })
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
    steps = storage.get_plan().get("steps") or []
    letters = storage.list_letters()
    letter = letters[-1] if letters else None

    if not text:
        return "Upload a letter, or ask what is still open.", ["Waiting for a question"]

    if any(word in lowered for word in ("book", "appointment", "termin", "id austria")):
        return (
            "I won't take a police-station slot from here. Nothing is booked.",
            ["Stopped before booking"],
        )

    if lowered.startswith("new letter:"):
        if not letter:
            return "The file is saved. I could not read a letter in it.", ["Read the upload"]
        return _letter_reply(letter), ["Read the letter and checked your documents"]

    if lowered.startswith("document received:"):
        return _document_reply(text)

    if any(word in lowered for word in ("send", "e-mail", "email")):
        return _send_reply(letter), ["Did not send an email"]

    if "reply in german" in lowered or "write a reply" in lowered:
        return _german_reply(letter), ["Opened the German draft"]

    if "missing" in lowered:
        return _missing_reply(letter), ["Checked the documents against the letter"]

    if letter and any(word in lowered for word in ("letter", "ma 35", "ma35", "bad", "explain", "deadline")):
        return _letter_reply(letter), ["Read the letter and checked your documents"]

    if steps and any(word in lowered for word in ("plan", "step", "left", "open", "permit", "bank", "tuition", "insurance")):
        return _plan_reply(steps, letter), ["Read the saved plan"]

    if not steps and not letter:
        return (
            "The plan is empty. Press Reset demo to load Olena's sample papers, or drop a letter here.",
            ["No demo person is loaded yet"],
        )

    if letter:
        return _letter_reply(letter), ["Read the letter and checked your documents"]
    return _plan_reply(steps, letter), ["Read the saved plan"]


def _spoken(value):
    from datetime import datetime
    from agent import config
    parsed = knowledge.parse_date(value)
    if not parsed:
        return ""
    today = datetime.now(config.TZ).date()
    text = str(parsed.day) + " " + _MONTHS[parsed.month - 1]
    if parsed.year != today.year:
        text += " " + str(parsed.year)
    return text


def _split(letter):
    required = list((letter or {}).get("required_documents") or [])
    vault = [doc for doc in storage.list_documents() if not doc.get("replaced")]
    have = [doc_type for doc_type in required if any(doc.get("type") == doc_type for doc in vault)]
    missing = [doc_type for doc_type in required if doc_type not in have]
    return have, missing


def _names(doc_types):
    labels = [_LABELS.get(doc_type, "a document") for doc_type in doc_types]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def _letter_reply(letter):
    due = _spoken(letter.get("deadline"))
    have, missing = _split(letter)
    sender = letter.get("sender") or "The office"
    total = len(have) + len(missing)
    first = sender + " needs " + str(total) + " documents to renew your permit"
    first += ", by " + due + "." if due else "."
    second = "If you miss that date, they can reject the application."
    if missing:
        third = "You already have " + str(len(have)) + ". Send me the other " + str(len(missing)) + " and I'll finish the reply."
    else:
        third = "All 5 documents are here. Your reply is ready to review."
    return " ".join((first, second, third))


def _document_reply(text):
    kind = ""
    if ", type " in text:
        kind = text.split(", type ", 1)[1].strip()
    names = {
        "bank": "the bank statement",
        "insurance": "the health insurance",
        "enrollment": "the enrolment confirmation",
    }
    label = names.get(kind) or _LABELS.get(kind) or kind or "this file"
    return "Saved " + label + ".", ["Saved the document"]


def _missing_reply(letter):
    if not letter:
        return "Upload the letter first. Then I can say what is still missing."
    have, missing = _split(letter)
    if not missing:
        return "Nothing from the letter is missing. The German draft is ready to review."
    return (
        "You still need " + _names(missing) + ". "
        + str(len(have)) + " of " + str(len(have) + len(missing)) + " are already in."
    )


def _german_reply(letter):
    if not letter:
        return "There is no draft yet. Upload the letter first."
    ref = letter.get("reference_number") or ""
    if ref:
        return "The German draft is in the case, with Geschäftszahl " + str(ref) + ". Open Review and send to read it."
    return "The German draft is in the case. Open Review and send to read it."


def _send_reply(letter):
    if not letter:
        return "There is no draft yet. Upload the letter first. Nothing was sent."
    emails = letter.get("reply_emails") or []
    if emails:
        return "The letter prints " + ", ".join(emails) + ". Nothing was sent."
    return "The letter has no email address printed on it. Nothing was sent."


def _plan_reply(steps, letter):
    open_steps = [step for step in steps if step.get("status") != "done"]
    names = [_SHORT.get(step.get("id"), step.get("title") or "a step") for step in open_steps]
    if not names:
        line = "Nothing on the plan is still open."
    elif len(names) == 1:
        line = names[0][:1].upper() + names[0][1:] + " is still open."
    else:
        line = "Still open: " + ", ".join(names[:-1]) + " and " + names[-1] + "."
    if letter and letter.get("deadline"):
        line += " The letter wants an answer by " + _spoken(letter.get("deadline")) + "."
    return line
