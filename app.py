"""Website for AmtsBuddy. One page, plus the JSON that page calls.

This file never sends email and never books an appointment. A missing teammate
function falls back to Olena's sample files and is labelled demo data.
"""

import importlib
import json
import logging
import tempfile
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from agent import config

log = logging.getLogger("amtsbuddy.web")

WEB = config.BASE_DIR / "web" / "index.html"
OLENA = config.BASE_DIR / "demo_people" / "1_Olena_nonEU_student"
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_BYTES = 12 * 1024 * 1024
NOT_BOOKED_YET = "👉 Not booked yet – press ✅ Book it"
_CHAT_UNAVAILABLE = "AI chat is unavailable right now. Your check and letter still work."
_UNREADABLE = "Could not read this file. Try again."
_UPLOAD_LOCK = threading.Lock()
_FILE_TYPES = {
    "passport": "passport",
    "passport_photo": "photo",
    "photo": "photo",
    "residence_permit": "residence_permit",
    "meldezettel": "meldezettel",
    "meldezettel_form": "meldezettel",
    "enrolment_confirmation": "enrolment_confirmation",
    "study_success": "study_success",
    "health_insurance": "health_insurance",
    "financial_proof": "financial_proof",
    "rental_contract": "rental_contract",
}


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
        log.exception("chat failed")
        demo = True
        result = {
            "reply": _CHAT_UNAVAILABLE,
            "actions": [],
            "confirmations": [],
            "demo": True,
        }
    if not isinstance(result, dict):
        result = {"reply": str(result), "actions": [], "confirmations": []}
    reply = result.get("reply") or ""
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    if _ai_unavailable(reply):
        reply = _CHAT_UNAVAILABLE
        try:
            from agent import storage
            storage.replace_last_assistant(reply)
        except Exception:
            log.error("could not replace the chat reply")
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
    if not _UPLOAD_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Already reading a file.")
    demo = _demo_mode()
    tmp_path = None
    try:
        tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        tmp.write(raw)
        tmp.close()
        tmp_path = Path(tmp.name)
        warning = await run_in_threadpool(_upload_scam_warning, tmp_path)
        if warning:
            reply = warning.get("reply") or "This looks like a scam, not a real letter."
            actions = ["Stopped a suspected scam"]
            _remember_scam_warning(name, reply, actions)
            return _envelope({
                "ok": True,
                "demo": demo,
                "type": warning.get("type") or "suspected_scam",
                "letter": False,
                "reply": reply,
                "actions": actions,
                "messages": _recent_messages(),
            })
        config.VAULT_DIR.mkdir(parents=True, exist_ok=True)
        dest = config.VAULT_DIR / (uuid.uuid4().hex + suffix)
        dest.write_bytes(raw)
        result = await run_in_threadpool(_ingest, dest, name, suffix, demo)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        _UPLOAD_LOCK.release()
    reply = result.get("reply") or result.get("error") or "Saved the file."
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    actions = result.get("actions") or ["Saved the upload"]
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


def _ai_unavailable(reply):
    text = (reply or "").lower()
    return any(part in text for part in (
        "the ai is busy",
        "did not answer in time",
        "could not be reached",
        "the ai returned status",
        "a reply i could not read",
    ))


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
    have_count = sum(1 for row in rows if row["have"])
    renewal = _ma35_renewal_letter(letter)
    decode = _decode_saved_letter(letter, vault)
    notice = _notice_from_decode(decode) if decode else None
    sender = ""
    if notice and notice.get("sender"):
        sender = notice["sender"]
    elif letter.get("sender"):
        sender = str(letter.get("sender"))
    if renewal:
        title = "Residence permit renewal"
        case_name = sender or "MA 35"
    elif sender:
        title = sender
        case_name = sender
    else:
        title = "Letter"
        case_name = "Letter"
    due = ""
    relative = ""
    if notice:
        due = notice.get("deadline") or ""
        relative = notice.get("relative") or ""
    if not due:
        due = _spoken_date(letter.get("deadline"), today)
    deadline_value = letter.get("deadline")
    if not deadline_value and decode and isinstance(decode.get("most_urgent"), dict):
        deadline_value = decode["most_urgent"].get("due_date")
    return {
        "id": letter.get("id"),
        "sender": sender,
        "title": title,
        "case_name": case_name,
        "step_id": step_id,
        "due": due,
        "relative": relative,
        "when": due or relative,
        "days_left": _days_between(deadline_value, today),
        "reference_number": letter.get("reference_number") or "",
        "rows": rows,
        "have_count": have_count,
        "total": len(rows),
        "draft": _draft(letter, profile),
        "ma35": renewal,
        "notice": None if renewal else notice,
    }


def _decorate(payload):
    try:
        today = _today()
        payload = dict(payload)
        payload["today"] = today.isoformat()
        vault = _active_vault()
        profile = payload.get("profile") or {}
        steps = payload.get("steps") or []
        raw_letters = _unique_letters(payload.get("letters") or [])
        payload["letters"] = [
            _present_letter(letter, vault, today, steps, profile)
            for letter in raw_letters
        ]
        active = _active_letter(raw_letters)
        payload["active_letter_id"] = active.get("id") if active else None
        renewal_open = any(_ma35_renewal_letter(letter) for letter in raw_letters)
        payload["renewal"] = {
            "preflight": _stored_preflight() if renewal_open else None,
            "mail": _stored_draft() if renewal_open else None,
            "pack": _stored_pack() if renewal_open else None,
        }
        if active and _ma35_renewal_letter(active):
            payload["preflight"] = payload["renewal"]["preflight"]
            payload["mail"] = payload["renewal"]["mail"]
            payload["pack"] = payload["renewal"]["pack"]
            payload["notice"] = None
        else:
            payload["preflight"] = None
            payload["mail"] = None
            payload["pack"] = None
            shown = next((item for item in payload["letters"] if item.get("id") == payload["active_letter_id"]), None)
            payload["notice"] = (shown or {}).get("notice")
        payload["scam"] = _stored_scam()
    except Exception:
        log.error("could not prepare the case")
    return payload


_WANTS = {
    "request_documents": "They want documents that are still missing.",
    "decision": "This is a decision.",
    "fine": "This is a fine.",
    "summons": "They want you to appear in person.",
    "payment_demand": "They want a payment.",
    "hearing_request": "They want your written comment before they decide.",
    "rejection": "The application was turned away or refused.",
    "information": "This letter gives you information.",
}


def _money_text(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    return f"{number:,.2f}"


def _relative_deadline(decode):
    for item in decode.get("deadlines") or []:
        if item.get("due_date") or item.get("counted_from") != "delivery":
            continue
        note = str(item.get("note") or "")
        head = note.split(" from ", 1)[0].strip()
        if head:
            return head + " from delivery"
    appeal = decode.get("appeal") if isinstance(decode.get("appeal"), dict) else None
    if appeal and appeal.get("period") and not appeal.get("due_date"):
        return str(appeal["period"]) + " from delivery"
    return ""


def _unique_letters(letters):
    """The same letter uploaded twice stays one case."""
    seen = set()
    unique = []
    for letter in reversed(list(letters or [])):
        text = " ".join(str(letter.get("raw_text") or letter.get("text") or "").split())
        key = text or str(letter.get("reference_number") or letter.get("id") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(letter)
    unique.reverse()
    return unique


def _active_letter(letters):
    """A document upload returns to the open MA 35 renewal. A letter selects itself."""
    if not letters:
        return None
    try:
        from agent import storage
        upload = storage.get_state().get("last_upload")
    except Exception:
        upload = None
    if isinstance(upload, dict) and upload.get("type") and upload.get("type") != "official_letter":
        for letter in reversed(letters):
            if _ma35_renewal_letter(letter):
                return letter
    return letters[-1]


def _decode_saved_letter(letter, vault):
    text = letter.get("raw_text") or letter.get("text") or ""
    if not str(text).strip():
        return None
    try:
        from agent import letter_decoder
        return letter_decoder.run_tool({
            "text": text,
            "letter_date": letter.get("letter_date") or letter.get("date"),
            "vault_doc_types": [doc.get("type") for doc in vault or []],
        })
    except Exception:
        log.error("saved letter could not be decoded")
        return None


def _notice_from_decode(decode):
    """Facts from one decoded letter. Empty fields stay empty."""
    if not isinstance(decode, dict):
        return None
    urgent = decode.get("most_urgent") if isinstance(decode.get("most_urgent"), dict) else {}
    due = urgent.get("due_date") or ""
    amount = ""
    if decode.get("refund") not in (None, ""):
        amount = _money_text(decode.get("refund"))
    else:
        amounts = decode.get("amounts") or []
        if amounts and isinstance(amounts[0], dict) and amounts[0].get("amount") is not None:
            amount = _money_text(amounts[0].get("amount"))
    kind = decode.get("letter_type") or ""
    return {
        "sender": decode.get("authority") or "",
        "wants": _WANTS.get(kind, ""),
        "amount": amount,
        "deadline": _spoken_date(due, _today()) if due else "",
        "relative": "" if due else _relative_deadline(decode),
        "next_step": decode.get("next_step") or "",
    }


def _stored_notice():
    """Facts from the last decoded letter. Empty fields stay empty."""
    try:
        from agent import storage
        decode = storage.get_state().get("last_decode")
    except Exception:
        log.error("decoded letter could not be read")
        return None
    return _notice_from_decode(decode)


def _stored_scam():
    """The scam warning only while the latest upload is that letter."""
    try:
        from agent import storage
        check = storage.get_state().get("last_scam_check")
        if not isinstance(check, dict) or check.get("verdict") != "likely_scam":
            return None
        messages = storage.last_messages(40)
    except Exception:
        log.error("scam check could not be read")
        return None
    upload_index = None
    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].get("content") or ""
        if messages[index].get("role") == "user" and content.startswith("Uploaded "):
            upload_index = index
            break
    if upload_index is None:
        return None
    for message in messages[upload_index + 1:]:
        if message.get("role") != "assistant":
            continue
        text = (message.get("content") or "").lower()
        if "looks like a scam" in text or "likely a scam" in text:
            return {"warning": "Likely a scam. Don't pay, don't click."}
        return None
    return None


def _ma35_renewal_letter(letter):
    text = " ".join(
        str(letter.get(key) or "")
        for key in ("raw_text", "text", "what_they_want", "sender")
    ).lower()
    ma35 = "ma 35" in text or "ma35" in text or "magistratsabteilung 35" in text
    renewal = "aufenthalt" in text and (
        "verlänger" in text or "verlanger" in text or "nachreichung" in text
    )
    return ma35 and renewal


def _stored_preflight():
    try:
        from agent import storage
        saved = storage.get_state().get("last_preflight")
        if isinstance(saved, dict) and saved.get("status"):
            return saved
        return _refresh_preflight()
    except Exception:
        log.error("preflight could not be read")
        return None


def _stored_draft():
    try:
        from agent import storage
        saved = storage.get_state().get("last_draft")
        if isinstance(saved, dict):
            draft = {
                "to": saved.get("to") or "",
                "subject": saved.get("subject") or "",
                "body": saved.get("body") or "",
                "attachments": list(saved.get("attachments") or []),
            }
            return _draft_for_renewal(draft)
    except Exception:
        log.error("draft could not be read")
    return None


def _draft_for_renewal(draft):
    """Keep the MA 35 reply on the renewal letter, even if another letter arrived later."""
    letter = None
    try:
        from agent import storage
        for item in reversed(storage.list_letters() or []):
            if _ma35_renewal_letter(item):
                letter = item
                break
    except Exception:
        log.error("renewal letter could not be read")
        return draft
    reference = (letter or {}).get("reference_number") or ""
    blob = (draft.get("subject") or "") + "\n" + (draft.get("body") or "")
    if not letter or not reference or reference in blob:
        return draft
    try:
        from agent import gmail
        from agent import storage
        profile = storage.get_profile()
        name, dob, address = gmail._person(profile)
        attached, _missing = gmail._attachments(letter, None)
        pack = storage.get_state().get("last_pack")
        if isinstance(pack, dict) and pack.get("pdf_path"):
            attached.append({
                "type": "submission_pack",
                "label": Path(pack["pdf_path"]).name,
                "english": "submission pack",
                "file_path": pack["pdf_path"],
            })
        return {
            "to": gmail._recipient(letter, None),
            "subject": gmail._subject(reference, name, "Nachreichung von Unterlagen"),
            "body": gmail._german_body(
                letter, name, dob, address, reference, "Nachreichung von Unterlagen", attached
            ),
            "attachments": [item.get("type") for item in attached],
        }
    except Exception:
        log.error("renewal draft could not be rebuilt")
        return draft


def _refresh_preflight():
    from agent import storage
    tools = importlib.import_module("agent.tools")
    result = tools.run_tool("run_preflight", {})
    if isinstance(result, dict):
        storage.update_state(last_preflight=result)
        return result
    return None


def _pack_file():
    """The PDF saved by the last upload. Never a path chosen by the browser."""
    from agent import storage
    pack = storage.get_state().get("last_pack")
    if not isinstance(pack, dict):
        return None
    raw = pack.get("pdf_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    root = config.OUTPUT_DIR.resolve()
    try:
        path = Path(raw).resolve()
    except OSError:
        return None
    if path.parent != root or path.suffix.lower() != ".pdf" or not path.is_file():
        return None
    return path


def _stored_pack():
    path = _pack_file()
    if path is None:
        return None
    from agent import storage
    pack = storage.get_state().get("last_pack") or {}
    return {
        "available": True,
        "page_count": pack.get("page_count"),
        "summary": pack.get("summary_text") or "",
    }


@app.get("/api/pack")
def download_pack():
    path = _pack_file()
    if path is None:
        raise HTTPException(status_code=404, detail="There is no PDF for MA 35 yet.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=path.name,
        content_disposition_type="inline",
    )


def _file_card(name):
    try:
        from agent import storage
        storage.append_message({
            "role": "user",
            "content": "Uploaded " + name,
            "channel": "web",
        })
    except Exception:
        log.error("could not store the file card")


def _upload_scam_warning(path):
    """Same gate as the upload pipeline: stop a likely scam before anything is saved."""
    from agent.pipeline import _scam_warning
    return _scam_warning(str(path))


def _remember_scam_warning(name, reply, actions):
    try:
        from agent import storage
        storage.append_message({"role": "user", "content": "Uploaded " + name, "channel": "web"})
        storage.append_message({
            "role": "assistant",
            "content": reply,
            "channel": "web",
            "actions": actions,
        })
        storage.append_activity({"text": actions[0] if actions else "Stopped a suspected scam", "tool": "upload"})
    except Exception:
        log.error("could not store the scam warning in the chat")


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


def _unreadable(demo):
    reply = _UNREADABLE
    _show_reply_once(reply)
    return {
        "ok": False,
        "demo": bool(demo),
        "type": "",
        "reply": reply,
        "actions": ["Could not read the file"],
    }


def _ingest(dest, name, suffix, demo):
    _file_card(name)
    try:
        from agent.pipeline import handle_upload
        result = handle_upload(str(dest), channel="web")
    except Exception:
        log.error("upload pipeline failed")
        return _unreadable(demo)
    if not isinstance(result, dict):
        if not demo:
            return _unreadable(demo)
        return _sample_file(dest, name, suffix)
    result = dict(result)
    reply = result.get("reply") or ""
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    result["reply"] = reply
    _show_reply_once(reply)
    if result.get("type") == "official_letter":
        result["letter"] = True
    result["demo"] = bool(demo)
    return result


def _show_reply_once(reply):
    """The pipeline already stores its reply. Add it only when that did not happen."""
    if not reply:
        return
    try:
        from agent import storage
        for message in reversed(storage.last_messages(8)):
            if message.get("role") == "assistant":
                if message.get("content") == reply:
                    return
                break
        storage.append_message({
            "role": "assistant",
            "content": reply,
            "channel": "web",
            "actions": [],
        })
    except Exception:
        log.error("could not store the upload reply")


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


def _add_known_file(path):
    """Demo papers are known by their file name. Do not run them through receive_file."""
    from agent import intake
    from agent import storage
    text = ""
    if path.suffix.lower() == ".pdf":
        read = intake.read_file(str(path))
        if isinstance(read, dict):
            text = read.get("text") or ""
    classified = intake.classify_document(text)
    doc_type = _FILE_TYPES.get(path.stem.lower(), "other")
    storage.add_document(
        doc_type,
        _LABELS.get(doc_type, path.name),
        str(path),
        issue_date=classified.get("issue_date"),
        valid_until=classified.get("expiry_date"),
    )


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
    for folder_name in ("already_in_vault", "send_during_demo"):
        folder = OLENA / folder_name
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_file():
                _add_known_file(path)
    for letter in list(storage.list_letters()):
        storage.delete_letter(letter.get("id"))
    with storage.edit_plan() as plan:
        for step in plan.get("steps") or []:
            step.pop("letter_id", None)
        _apply_rules(plan)
    storage.update_state(last_pack=None)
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
