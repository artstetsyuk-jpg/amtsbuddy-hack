"""Website for AmtsBuddy. One page, plus the JSON that page calls.

This file never sends email and never books an appointment. A missing teammate
function falls back to Olena's sample files and is labelled demo data.
"""

import importlib
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from agent import config

log = logging.getLogger("amtsbuddy.web")

WEB = config.BASE_DIR / "web" / "index.html"
OLENA = config.BASE_DIR / "demo_people" / "1_Olena_nonEU_student"
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_BYTES = 12 * 1024 * 1024
NOT_BOOKED_YET = "👉 Not booked yet – press ✅ Book it"


class ChatBody(BaseModel):
    message: str = ""


class ConfirmBody(BaseModel):
    step_id: str = ""
    choice: str = "no"


def _demo_mode():
    return not (config.XAI_API_KEY or "").strip()


def _envelope(payload, status=200):
    body = dict(payload)
    body["demo"] = bool(body.get("demo") or _demo_mode())
    return JSONResponse(body, status_code=status)


def _say(text):
    """Keep an honest note in the chat. It is plain text, never a claim that mail went out."""
    try:
        from agent import storage
        storage.append_message({
            "role": "assistant",
            "content": text,
            "channel": "web",
            "actions": [],
        })
        storage.append_activity({"text": text, "tool": "web"})
    except Exception:
        log.error("could not store the note")


def _start_worker():
    """Start the background worker only when that module exists."""
    try:
        worker = importlib.import_module("agent.worker")
    except ImportError:
        return
    start = getattr(worker, "start_background", None)
    if not callable(start):
        return
    try:
        start()
    except Exception:
        log.error("worker did not start")


@asynccontextmanager
async def _lifespan(_app):
    _start_worker()
    yield


app = FastAPI(lifespan=_lifespan)


@app.get("/")
def home():
    if not WEB.is_file():
        raise HTTPException(status_code=500, detail="The page is missing.")
    return FileResponse(WEB, media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/api/plan")
def plan():
    try:
        from agent import storage
        payload = {
            "profile": storage.get_profile(),
            "steps": (storage.get_plan() or {}).get("steps") or [],
            "letters": storage.list_letters(),
            "messages": storage.last_messages(80),
        }
        demo = False
    except Exception:
        log.error("plan could not be read")
        payload = _olena_snapshot()
        demo = True
    payload["demo"] = demo
    return _envelope(_decorate(payload))


@app.get("/api/activity")
def activity():
    try:
        from agent import storage
        items = storage.last_activity(40)
        demo = False
    except Exception:
        log.error("activity could not be read")
        items = [{
            "text": "Sample activity for Olena Kovalenko. Nothing was sent or booked.",
        }]
        demo = True
    return _envelope({"demo": demo, "items": items})


@app.post("/api/chat")
def chat(body: ChatBody):
    message = (body.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Write a message first.")
    demo = _demo_mode()
    try:
        if demo:
            from agent.fake_brain import run_agent
        else:
            from agent.brain import run_agent
        result = run_agent(user_message=message, channel="web")
    except Exception:
        log.error("chat failed")
        demo = True
        result = {
            "reply": "I could not finish that. Everything saved so far is still here. Nothing was sent.",
            "actions": ["Stopped before any send or booking"],
            "confirmations": [],
            "demo": True,
        }
    if not isinstance(result, dict):
        result = {"reply": str(result), "actions": [], "confirmations": []}
    reply = result.get("reply") or ""
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    messages = _recent_messages()
    return _envelope({
        "demo": demo or bool(result.get("demo")),
        "reply": reply,
        "actions": result.get("actions") or [],
        "confirmations": result.get("confirmations") or [],
        "messages": messages,
    })


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    name = " ".join(Path(file.filename or "upload").name.split()) or "upload"
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(status_code=400, detail="Upload a photo (JPG or PNG) or a PDF.")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="That file is empty.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="That file is larger than 12 MB.")
    config.VAULT_DIR.mkdir(parents=True, exist_ok=True)
    dest = config.VAULT_DIR / (uuid.uuid4().hex + suffix)
    dest.write_bytes(raw)
    demo = _demo_mode()
    result = _ingest(dest, name, suffix, demo)
    reply = result.get("reply") or result.get("error") or "Saved the file."
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    actions = result.get("actions") or ["Saved the upload"]
    shown = result.get("display_name") or name
    _remember_upload(shown, reply, actions)
    return _envelope({
        "ok": bool(result.get("ok", True)),
        "demo": demo or bool(result.get("demo")),
        "type": result.get("type") or "",
        "letter": bool(result.get("letter") or result.get("type") == "official_letter"),
        "reply": reply,
        "actions": actions,
        "messages": _recent_messages(),
    })


@app.post("/api/confirm")
def confirm(body: ConfirmBody):
    choice = (body.choice or "no").strip().lower()
    if choice not in ("book", "decline", "send", "no"):
        choice = "no"
    message = _confirm_message(choice)
    if not message.endswith("."):
        message += "."
    try:
        from agent import storage
        if _is_demo_person(storage.get_profile()):
            message += " Demo people never take a real slot."
        if body.step_id:
            with storage.edit_plan() as plan:
                step = _find_step(plan, body.step_id)
                if step is not None:
                    step["person_choice"] = choice
                    _keep_unsent(step)
        _say(message)
    except Exception:
        log.error("confirm could not be saved")
        return _envelope({
            "ok": True,
            "demo": True,
            "sent": False,
            "booked": False,
            "message": message,
        })
    return _envelope({"ok": True, "sent": False, "booked": False, "message": message})


@app.post("/api/step/{step_id}/done")
def step_done(step_id: str):
    return _set_step(step_id, done=True)


@app.post("/api/step/{step_id}/redo")
def step_redo(step_id: str):
    return _set_step(step_id, done=False)


@app.post("/api/demo/reset")
def reset_demo():
    try:
        _load_olena()
    except Exception:
        log.error("demo reset failed")
        return _envelope({
            "ok": False,
            "demo": True,
            "error": "Could not load Olena's sample papers.",
        }, status=500)
    return _envelope({
        "ok": True,
        "demo": True,
        "message": "Loaded Olena's sample papers. No letters. Nothing was sent or booked.",
    })


def _recent_messages():
    try:
        from agent import storage
        return storage.last_messages(80)
    except Exception:
        return []


_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_LETTER_ORDER = (
    "health_insurance",
    "rental_contract",
    "enrolment_confirmation",
    "study_success",
    "financial_proof",
)
_LABELS = {
    "health_insurance": "Health insurance",
    "rental_contract": "Rental contract",
    "enrolment_confirmation": "Enrolment confirmation",
    "study_success": "Proof of 16 ECTS",
    "financial_proof": "Bank statements, 3 months",
    "enrollment": "Enrolment confirmation",
    "bank": "Bank statements, 3 months",
    "insurance": "Health insurance",
    "passport": "Passport",
    "residence_permit": "Residence permit",
    "photo": "Passport photo",
    "meldebestaetigung": "Registration confirmation",
    "meldezettel": "Registration confirmation",
    "meldezettel_form": "Registration form",
    "official_letter": "Letter",
}
_TEXT_CACHE = {}


def _today():
    return datetime.now(config.TZ).date()


def _parse_day(value):
    try:
        from agent import knowledge
        return knowledge.parse_date(value)
    except Exception:
        return None


def _spoken_date(value, today=None):
    parsed = _parse_day(value)
    if not parsed:
        return ""
    text = str(parsed.day) + " " + _MONTHS[parsed.month - 1]
    if today is not None and parsed.year != today.year:
        text += " " + str(parsed.year)
    return text


def _days_between(deadline, today):
    parsed = _parse_day(deadline)
    if not parsed:
        return None
    return (parsed - today).days


def _text_of(path):
    key = str(path)
    if key in _TEXT_CACHE:
        return _TEXT_CACHE[key]
    text = _pdf_text(path) if key.lower().endswith(".pdf") else ""
    _TEXT_CACHE[key] = text
    return text


# The document's own heading, not a word that happens to appear in a field.
_HEADINGS = (
    ("official_letter", ("aufforderung zur nachreichung",)),
    ("study_success", ("studienerfolgsnachweis",)),
    ("enrolment_confirmation", ("studienbestätigung", "confirmation of enrolment")),
    ("financial_proof", ("kontoauszug",)),
    ("rental_contract", ("mietvertrag",)),
    ("meldezettel", ("bestätigung der meldung",)),
    ("health_insurance", ("versicherungsbestätigung",)),
    ("residence_permit", ("aufenthaltstitel",)),
    ("passport", ("passport",)),
)


def _heading_zone(text):
    """Lines that name the document, stopping when the body starts."""
    lines = []
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        lowered = line.lower()
        if lowered.startswith("es wird bestätigt") or lowered.startswith("sehr geehrte"):
            break
        if len(line) > 160:
            break
        lines.append(line)
    return lines


def _recognize(text):
    """Return the document type from its title, or None when the title is not clear."""
    blob = " ".join(_heading_zone(text)).lower()
    if not blob:
        return None
    found = []
    for kind, phrases in _HEADINGS:
        if any(phrase in blob for phrase in phrases):
            found.append(kind)
    if "official_letter" in found:
        return "official_letter"
    if len(found) == 1:
        return found[0]
    return None


def _vault_has(doc_type, vault):
    for doc in vault:
        if doc.get("replaced") or doc.get("type") == "official_letter":
            continue
        if doc.get("type") == doc_type:
            return True
    return False


def _already_had(kind, path):
    path_text = str(path)
    return any(
        doc.get("type") == kind
        and not doc.get("replaced")
        and doc.get("file_path") != path_text
        for doc in _active_vault()
    )


def _retitle(path, kind):
    """Store the file under the title we recognised, and undo a wrong label."""
    from agent import storage
    path_text = str(path)
    label = _LABELS.get(kind, "Document")
    touched = [doc for doc in storage.list_documents() if doc.get("file_path") == path_text]
    wrong_types = {doc.get("type") for doc in touched if doc.get("type") != kind}
    if touched:
        for doc in touched:
            storage.update_document(doc["id"], type=kind, replaced=False, title=label)
    else:
        storage.add_document(kind, label, path_text, summary=label)
    if not wrong_types:
        return
    for doc in storage.list_documents():
        if doc.get("file_path") == path_text or not doc.get("replaced"):
            continue
        if doc.get("type") not in wrong_types:
            continue
        other = _recognize(_text_of(doc.get("file_path") or ""))
        if other:
            storage.update_document(doc["id"], type=other, replaced=False, title=_LABELS.get(other, "Document"))


def _refresh_rules():
    try:
        from agent import knowledge
        from agent import storage
        with storage.edit_plan() as plan:
            knowledge.apply_auto_rules(plan)
    except Exception:
        log.error("plan rules could not be applied")


def _active_vault():
    try:
        from agent import storage
        return [doc for doc in storage.list_documents() if not doc.get("replaced")]
    except Exception:
        return []


def _spoken_letter():
    try:
        from agent import storage
        letters = storage.list_letters()
    except Exception:
        return "The file is saved."
    if not letters:
        return "The file is saved."
    letter = letters[-1]
    required = list(letter.get("required_documents") or [])
    vault = _active_vault()
    have = [doc_type for doc_type in required if _vault_has(doc_type, vault)]
    missing = [doc_type for doc_type in required if doc_type not in have]
    due = _spoken_date(letter.get("deadline"), _today())
    sender = letter.get("sender") or "The office"
    total = len(required)
    first = "No, it's not a rejection. " + sender + " needs " + str(total) + " documents to renew your permit"
    first += ", by " + due + "." if due else "."
    second = "If you miss that date, they can reject the application."
    if missing:
        third = (
            "You already have " + str(len(have))
            + ". Send me the other " + str(len(missing))
            + " and I'll finish the reply."
        )
    else:
        third = "All 5 documents are here. Your reply is ready to review."
    return " ".join((first, second, third))


def _asked_types():
    try:
        from agent import storage
        letters = storage.list_letters()
    except Exception:
        letters = []
    if letters:
        required = list(letters[-1].get("required_documents") or [])
        if required:
            return required
    return list(_LETTER_ORDER)


def _spoken_upload(kind, had):
    if kind == "official_letter":
        return _spoken_letter(), ["Read the letter and checked your documents"]
    if not kind:
        return (
            "I'm not sure what this file is. What document is it?",
            ["The title did not say what this is"],
        )
    label = _LABELS.get(kind, "Document")
    asked = _asked_types()
    if kind not in asked:
        text = "Saved. MA 35 did not ask for this one."
        if had:
            text += " You already had this."
        return text, ["Read the document title"]
    if had:
        return "Saved. You already had this.", ["Read the document title"]
    vault = _active_vault()
    have = sum(1 for doc_type in asked if _vault_has(doc_type, vault))
    if have >= len(asked):
        return (
            "All 5 documents are here. Your reply is ready to review.",
            ["Checked the documents against the letter"],
        )
    return label + " is now in the case.", ["Checked this against the letter"]


def _draft(letter, profile):
    ref = letter.get("reference_number") or ""
    text = "Sehr geehrte Damen und Herren, im Anhang übermittle ich Ihnen die angeforderten Unterlagen"
    if ref:
        text += " zur Geschäftszahl " + str(ref)
    text += "."
    name = " ".join(
        part for part in (profile.get("first_name"), profile.get("last_name")) if part
    )
    if name:
        text += "\n\nMit freundlichen Grüßen\n" + name
    return text


def _present_letter(letter, vault, today, steps, profile):
    required = list(letter.get("required_documents") or [])
    ordered = [doc_type for doc_type in _LETTER_ORDER if doc_type in required]
    ordered += [doc_type for doc_type in required if doc_type not in ordered]
    rows = []
    for doc_type in ordered:
        rows.append({
            "label": _LABELS.get(doc_type, "Document"),
            "have": _vault_has(doc_type, vault),
        })
    step_id = None
    for step in steps:
        if step.get("letter_id") and step.get("letter_id") == letter.get("id"):
            step_id = step.get("id")
            break
    if step_id is None:
        for step in steps:
            if step.get("id") == "residence_permit_renewal":
                step_id = step.get("id")
                break
    have_count = sum(1 for row in rows if row["have"])
    title = "Residence permit renewal" if step_id == "residence_permit_renewal" else (
        (letter.get("sender") or "Office") + " letter"
    )
    return {
        "id": letter.get("id"),
        "sender": letter.get("sender") or "Office",
        "title": title,
        "step_id": step_id,
        "due": _spoken_date(letter.get("deadline"), today),
        "days_left": _days_between(letter.get("deadline"), today),
        "reference_number": letter.get("reference_number") or "",
        "rows": rows,
        "have_count": have_count,
        "total": len(rows),
        "draft": _draft(letter, profile),
    }


def _decorate(payload):
    try:
        today = _today()
        payload = dict(payload)
        payload["today"] = today.isoformat()
        vault = _active_vault()
        profile = payload.get("profile") or {}
        steps = payload.get("steps") or []
        payload["letters"] = [
            _present_letter(letter, vault, today, steps, profile)
            for letter in (payload.get("letters") or [])
        ]
    except Exception:
        log.error("could not prepare the case")
    return payload


def _remember_upload(name, reply, actions):
    try:
        from agent import storage
        storage.append_message({"role": "user", "content": "Uploaded " + name, "channel": "web"})
        storage.append_message({
            "role": "assistant",
            "content": reply,
            "channel": "web",
            "actions": actions,
        })
        storage.append_activity({"text": actions[0] if actions else "Saved an upload", "tool": "upload"})
    except Exception:
        log.error("could not store the upload in the chat")


def _receive_file():
    try:
        intake = importlib.import_module("agent.intake")
    except ImportError:
        return None
    receive = getattr(intake, "receive_file", None)
    return receive if callable(receive) else None


def _ingest(dest, name, suffix, demo):
    if suffix in {".jpg", ".jpeg", ".png"} and demo:
        return _store_simple(
            dest,
            name,
            "photo",
            "I'm not sure what this picture is. What document is it?",
        )
    receive = _receive_file()
    if receive is None:
        return _sample_file(dest, name, suffix)
    try:
        result = receive(str(dest))
    except Exception:
        log.error("intake failed")
        return _sample_file(dest, name, suffix)
    if not isinstance(result, dict):
        return _sample_file(dest, name, suffix)
    result = dict(result)
    text = _text_of(dest) if suffix == ".pdf" else ""
    kind = _recognize(text)
    had = _already_had(kind, dest) if kind else False
    if kind:
        _retitle(dest, kind)
        result["type"] = kind
    elif result.get("type") == "official_letter":
        kind = "official_letter"
    _refresh_rules()
    reply, actions = _spoken_upload(kind, had)
    result["reply"] = reply
    result["actions"] = actions
    if kind == "official_letter" or result.get("type") == "official_letter":
        result["type"] = "official_letter"
        result["letter"] = True
        sender = str(result.get("sender") or "")
        if "MA 35" in sender or "Magistratsabteilung 35" in text:
            result["display_name"] = "Letter from MA 35.pdf"
    return result


def _store_simple(dest, name, doc_type, reply):
    try:
        from agent import storage
        storage.add_document(doc_type, name, str(dest), summary=reply)
    except Exception:
        log.error("could not store the file")
    return {
        "ok": True,
        "demo": True,
        "type": doc_type,
        "reply": reply,
        "actions": ["Saved the uploaded file"],
    }


def _sample_file(dest, name, suffix):
    """Used when intake is missing. Facts are copied only from text in the file."""
    text = _pdf_text(dest) if suffix == ".pdf" else ""
    if text and ("Geschäftszahl" in text or "Geschaeftszahl" in text or "2814467" in text):
        return _sample_letter(dest, text)
    return _store_simple(
        dest,
        name,
        "photo" if suffix in {".jpg", ".jpeg", ".png"} else "other",
        "Saved the file. The letter reader is not available, so this stays demo data. Nothing was sent.",
    )


def _sample_letter(dest, text):
    reference = "MA35-9/2814467-2026" if "MA35-9/2814467-2026" in text else ""
    deadline = "2026-12-22" if "22.12.2026" in text else ""
    wanted = ""
    for line in text.splitlines():
        compact = " ".join(line.split())
        if "Nachreichung" in compact or "Unterlagen" in compact:
            wanted = compact
            break
    required = []
    for doc_type, needle in (
        ("enrolment_confirmation", "Studienbestätigung"),
        ("study_success", "Studienerfolg"),
        ("health_insurance", "Krankenversicherung"),
        ("financial_proof", "Unterhaltsmittel"),
        ("rental_contract", "Mietvertrag"),
    ):
        if needle in text:
            required.append(doc_type)
    sender = "MA 35" if "Magistratsabteilung 35" in text else "Office"
    reply = (
        "Demo data from the uploaded letter. Sender: " + sender + ". "
        + ("Reference " + reference + ". " if reference else "No reference number was found in the file. ")
        + ("Deadline " + deadline + ". " if deadline else "No deadline was found in the file. ")
        + "No email address is printed in the letter. Nothing was sent."
    )
    try:
        from agent import storage
        letter = storage.save_letter({
            "sender": sender,
            "reference_number": reference or None,
            "deadline": deadline or None,
            "what_they_want": wanted,
            "required_documents": required,
            "reply_emails": [],
            "raw_text": text,
            "text": text,
            "file_path": str(dest),
        })
        with storage.edit_plan() as plan:
            for step in plan.get("steps") or []:
                if step.get("id") == "residence_permit_renewal" and "Verlänger" in text:
                    step["letter_id"] = letter.get("id")
                    if reference:
                        step["case_id"] = reference
                    if deadline:
                        step["deadline"] = deadline
    except Exception:
        log.error("could not store the sample letter")
    return {
        "ok": True,
        "demo": True,
        "type": "official_letter",
        "letter": True,
        "reply": reply,
        "actions": ["Used the letter text already in the file"],
    }


def _pdf_text(path):
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return ""


def _confirm_message(choice):
    if choice == "book":
        return "You pressed Book it. No appointment was booked. " + NOT_BOOKED_YET
    if choice == "send":
        return "You pressed Send. Nothing was sent. The draft is still only prepared."
    return "You said no. Nothing was sent and nothing was booked."


def _keep_unsent(step):
    booking = step.get("booking") if isinstance(step.get("booking"), dict) else None
    email = step.get("email") if isinstance(step.get("email"), dict) else None
    if booking is not None:
        booking["confirmed"] = False
        booking["status"] = "prepared"
    if email is not None:
        email["sent"] = False
        if email.get("status") == "sent":
            email["status"] = "draft"
    if step.get("booking_status") == "booked":
        step["booking_status"] = "prepared"
    if step.get("email_status") == "sent":
        step["email_status"] = "draft"


def _is_demo_person(profile):
    profile = profile or {}
    email = str(profile.get("email") or "").lower()
    name = (str(profile.get("first_name") or "") + " " + str(profile.get("last_name") or "")).lower()
    return email.endswith("@example.com") or "olena" in name or "demo" in email


def _find_step(plan, step_id):
    for step in plan.get("steps") or []:
        if step.get("id") == step_id:
            return step
    return None


def _apply_rules(plan):
    try:
        from agent import knowledge
        apply = getattr(knowledge, "apply_auto_rules", None)
        if callable(apply):
            apply(plan)
    except Exception:
        log.error("plan rules could not be applied")


def _set_step(step_id, done):
    try:
        from agent import storage
    except ImportError:
        return _envelope({"ok": False, "demo": True, "error": "The plan is not available yet."}, status=500)
    with storage.edit_plan() as plan:
        step = _find_step(plan, step_id)
        if step is None:
            missing = True
        else:
            missing = False
            if done:
                step["status"] = "done"
                step["done_by"] = "person"
            else:
                step["done_by"] = None
                if step.get("status") == "done":
                    step["status"] = "open"
                for key in ("booking_status", "email_status", "note", "person_choice"):
                    step.pop(key, None)
                _keep_unsent(step)
            _apply_rules(plan)
            step = _find_step(plan, step_id) or step
            title = step.get("title") or step_id
            status = step.get("status")
    if missing:
        return _envelope({"ok": False, "error": "That step is not in the plan."}, status=404)
    if done:
        text = "You marked “" + title + "” done."
    else:
        text = "Cleared the draft on “" + title + "”. Status is now " + str(status) + "."
    _say(text)
    return _envelope({"ok": True, "sent": False, "booked": False, "status": status, "message": text})


def _replace(name, data):
    """Clear one JSON file. Storage has no public clear, so this uses its atomic write."""
    from agent import storage
    with storage.LOCK:
        storage._save(name, data)


def _load_olena():
    from agent import storage
    profile = json.loads((OLENA / "profile.json").read_text(encoding="utf-8"))
    for name, empty in (
        ("vault", []),
        ("letters", []),
        ("chat", []),
        ("activity", []),
        ("plan", {"steps": []}),
        ("state", {}),
    ):
        _replace(name, empty)
    storage.save_profile(profile)
    if not _build_plan(profile):
        _replace("plan", {"steps": _sample_steps(profile)})
    vault = OLENA / "already_in_vault"
    receive = _receive_file()
    if vault.is_dir():
        for path in sorted(vault.iterdir()):
            if not path.is_file():
                continue
            if receive and path.suffix.lower() == ".pdf":
                try:
                    receive(str(path))
                    kind = _recognize(_text_of(path))
                    if kind and kind != "official_letter":
                        _retitle(path, kind)
                    continue
                except Exception:
                    log.error("sample file was stored without intake")
            storage.add_document("other", path.name, str(path), summary="Sample file from the demo person")
    for letter in list(storage.list_letters()):
        storage.delete_letter(letter.get("id"))
    with storage.edit_plan() as plan:
        for step in plan.get("steps") or []:
            step.pop("letter_id", None)
        _apply_rules(plan)
    storage.append_activity({
        "text": "Reset demo: loaded Olena Kovalenko's sample papers. No letter.",
        "tool": "reset",
    })


def _build_plan(profile):
    try:
        tools = importlib.import_module("agent.tools")
    except ImportError:
        return False
    build = getattr(tools, "build_plan", None)
    if not callable(build):
        return False
    build(
        citizenship=profile.get("citizenship"),
        role="student",
        move_in_date=profile.get("move_in"),
        permit_valid_until=profile.get("permit_valid_until"),
        address_street=profile.get("address_street"),
        address_zip=profile.get("address_zip"),
        already_done=profile.get("already_done") or [],
    )
    return True


def _sample_steps(profile):
    try:
        from agent import knowledge
        done = profile.get("already_done") or []
        keys = [
            "meldezettel",
            "health_insurance",
            "residence_permit_renewal",
            "bank_account",
            "tuition_fee",
        ]
        return [knowledge.make_step(key, profile, done) for key in keys if key in knowledge.STEPS]
    except Exception:
        return [{
            "id": "residence_permit_renewal",
            "title": "Renew your residence permit",
            "status": "open",
            "deadline": profile.get("permit_valid_until") or "",
            "why": "Sample step for Olena Kovalenko.",
            "documents_have": [],
            "documents_missing": [],
            "real_world": True,
        }]


def _olena_snapshot():
    try:
        profile = json.loads((OLENA / "profile.json").read_text(encoding="utf-8"))
    except Exception:
        profile = {"first_name": "Olena", "last_name": "Kovalenko"}
    return {
        "profile": profile,
        "steps": _sample_steps(profile),
        "letters": [],
        "messages": [],
    }
