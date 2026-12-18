"""Read a file the person sent, classify it, and store a document or a letter."""

import base64
import hashlib
import re
from pathlib import Path

from agent import config
from agent import knowledge
from agent import storage

CLASSIFIED_TYPES = (
    "passport",
    "meldezettel",
    "meldebestaetigung",
    "residence_permit",
    "study_success",
    "insurance",
    "enrollment",
    "bank",
    "rental_contract",
    "photo",
    "official_letter",
    "other",
)

# Classifier labels → the vault types the plan already uses.
VAULT_TYPES = {
    "passport": "passport",
    "meldezettel": "meldezettel_form",
    "meldebestaetigung": "meldezettel",
    "residence_permit": "residence_permit",
    "study_success": "study_success",
    "insurance": "health_insurance",
    "enrollment": "enrolment_confirmation",
    "bank": "financial_proof",
    "rental_contract": "rental_contract",
    "photo": "photo",
    "official_letter": "official_letter",
    "other": "other",
}

UNREADABLE_PHOTO = "I can't read this photo. Please take a sharper one or upload the PDF."
_PHOTO_TEXT = {}
_UNCLEAR = ("can't read", "cannot read", "unreadable", "unclear", "too blurry", "not readable")

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_DATE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}")
_GZ = re.compile(r"Gesch[aä]ftszahl:?\s*([A-Za-z0-9]+(?:[/\-][A-Za-z0-9]+)+)", re.I)

_REQUESTS = (
    ("enrolment_confirmation", ("studienbestätigung", "inskription")),
    ("study_success", ("studienerfolg",)),
    ("health_insurance", ("krankenversicherung",)),
    ("financial_proof", ("unterhaltsmittel", "kontoauszug", "finanzierung")),
    ("rental_contract", ("mietvertrag", "wohnrechtsnachweis")),
    ("passport", ("reisepass",)),
    ("photo", ("passfoto",)),
    ("meldezettel", ("meldebestätigung", "meldezettel")),
)


def read_file(path):
    file_path = _resolve(path)
    if file_path is None:
        return {"ok": False, "error": f"File not found: {path}"}
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(file_path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        return {"ok": True, "kind": "text", "text": text, "path": str(file_path)}
    if suffix == ".txt":
        return {"ok": True, "kind": "text", "text": file_path.read_text(encoding="utf-8"), "path": str(file_path)}
    if suffix in (".jpg", ".jpeg", ".png"):
        return {"ok": True, "kind": "image", "text": _image_to_text(file_path), "path": str(file_path)}
    return {"ok": False, "error": f"Cannot read {suffix or 'this file'}"}


def _resolve(path):
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    bundled = config.BASE_DIR / candidate
    if bundled.is_file():
        return bundled
    return None


def image_message(path):
    """Content block that shows the picture itself to the model."""
    file_path = Path(path)
    mime = "image/jpeg" if file_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": "Transcribe every word you can see. If this is a portrait photo, reply with the single word photo."},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
        ],
    }


def _image_to_text(path):
    """Transcribe a photo once. The same bytes are not sent to the model again."""
    key = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if key in _PHOTO_TEXT:
        return _PHOTO_TEXT[key]
    from agent import brain
    message = brain.llm_call([image_message(path)], None)
    content = message.get("content") if isinstance(message, dict) else ""
    text = content if isinstance(content, str) else ""
    _PHOTO_TEXT[key] = text
    return text


def photo_is_unclear(text):
    cleaned = (text or "").strip()
    if not cleaned:
        return True
    lowered = cleaned.lower()
    if lowered in ("photo", "portrait"):
        return False
    return any(marker in lowered for marker in _UNCLEAR)


def classify_document(text):
    raw = text or ""
    lowered = raw.lower()
    return {
        "type": _classify_type(lowered),
        "name": _person_name(raw),
        "issue_date": _issue_date(raw),
        "expiry_date": _expiry_date(raw, lowered),
        "summary": _one_line(raw, lowered),
    }


_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def _is_image(path):
    return Path(path).suffix.lower() in _IMAGE_SUFFIXES


def image_type(path, text):
    """Images are classified from the file name and any text already in hand. Never a passport."""
    blob = f"{Path(path).name} {text or ''}".lower()
    if not (text or "").strip() or any(word in blob for word in ("photo", "foto", "passfoto")):
        return "photo"
    kind = _classify_type(blob)
    if kind == "passport":
        return "photo"
    return kind


def _classify_type(lowered):
    if any(word in lowered for word in ("geschäftszahl", "geschaftszahl", "sehr geehrte", "magistratsabteilung", "aufforderung")):
        return "official_letter"
    if (
        "meldebestätigung" in lowered
        or "meldebestaetigung" in lowered
        or "bestätigung der meldung" in lowered
        or "bestaetigung der meldung" in lowered
    ):
        return "meldebestaetigung"
    if "meldezettel" in lowered:
        return "meldezettel"
    if any(word in lowered for word in ("studienerfolg", "erfolgsnachweis", "sammelzeugnis")) or re.search(r"\bects\b", lowered):
        return "study_success"
    if "reisepass" in lowered or "passport" in lowered:
        return "passport"
    if "aufenthaltstitel" in lowered or "aufenthaltsbewilligung" in lowered:
        return "residence_permit"
    if "krankenversicherung" in lowered or "health insurance" in lowered:
        return "insurance"
    if "studienbestätigung" in lowered or "inskription" in lowered or "enrol" in lowered:
        return "enrollment"
    if "kontoauszug" in lowered or "bank" in lowered:
        return "bank"
    if "mietvertrag" in lowered:
        return "rental_contract"
    if "passfoto" in lowered or lowered.strip() == "photo":
        return "photo"
    return "other"


def _person_name(text):
    match = re.search(r"(?:Frau|Herr)\s+([A-ZÄÖÜ][A-Za-zÄÖÜäöüß]+(?:\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß]+)+)", text)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    return None


def _issue_date(text):
    match = re.search(r"Wien,\s*(\d{1,2}\.\d{1,2}\.\d{4})", text)
    if match:
        parsed = knowledge.parse_date(match.group(1))
        return parsed.isoformat() if parsed else None
    return None


def _expiry_date(text, lowered):
    if _classify_type(lowered) == "official_letter":
        return None
    match = re.search(r"g[uü]ltig bis\s*(\d{1,2}\.\d{1,2}\.\d{4})", text, re.I)
    if not match:
        return None
    parsed = knowledge.parse_date(match.group(1))
    return parsed.isoformat() if parsed else None


def _one_line(text, lowered):
    if _classify_type(lowered) == "official_letter" and "aufenthalt" in lowered:
        return "MA 35 asks for the missing documents for a student residence-permit renewal."
    compact = re.sub(r"\s+", " ", text).strip()
    return compact[:160]


def _letter_fields(text):
    lowered = text.lower()
    deadline = _deadline(text)
    emails = []
    for address in _EMAIL.findall(text):
        if address in text and address not in emails:
            emails.append(address)
    reference = None
    gz = _GZ.search(text)
    if gz and gz.group(1) in text:
        reference = gz.group(1)
    sender = "MA 35" if "magistratsabteilung 35" in lowered or "ma 35" in lowered else _other_sender(lowered)
    lines = []
    if "verlänger" in lowered and "aufenthalt" in lowered:
        lines.append("MA 35 asks you to send the missing documents for your student residence-permit renewal.")
    elif sender:
        lines.append(f"{sender} wrote to you about your paperwork.")
    else:
        lines.append("An office wrote to you about your paperwork.")
    if "zurückgewiesen" in lowered:
        lines.append("If the documents are late, the application can be rejected.")
    requested = _requested_documents(lowered)
    return {
        "sender": sender,
        "letter_date": _issue_date(text),
        "reference_number": reference,
        "what_they_want": "\n".join(lines[:2]),
        "deadline": deadline,
        "required_documents": requested,
        "reply_emails": emails,
        "raw_text": text,
    }


def _deadline(text):
    match = re.search(
        r"bis\s+sp[aä]testens\s+(\d{1,2}\.\d{1,2}\.\d{4})",
        text,
        re.I,
    )
    if not match:
        match = re.search(r"\bFrist\b[^\d]{0,40}(\d{1,2}\.\d{1,2}\.\d{4})", text, re.I)
    if not match:
        return None
    parsed = knowledge.parse_date(match.group(1))
    return parsed.isoformat() if parsed else None


def _other_sender(lowered):
    if "ögk" in lowered or "oegk" in lowered or "gesundheitskasse" in lowered:
        return "ÖGK"
    return None


def _requested_documents(lowered):
    # The letter lists what to send. A Meldebestätigung mentioned only as proof is not a request
    # unless the letter is not already a residence-permit chase. Keep the keywords that appear.
    found = []
    for doc_type, words in _REQUESTS:
        if doc_type == "meldezettel" and "aufenthalt" in lowered:
            continue
        if any(word in lowered for word in words):
            found.append(doc_type)
    return found


def _letter_id(fields):
    reference = fields.get("reference_number")
    if reference:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", reference).strip("-")
        return "gz-" + slug
    return None


def _store_vault(path, classified, vault_type, reference_number=None):
    if _is_image(path):
        vault_type = VAULT_TYPES.get(classified.get("type"), vault_type)
        if vault_type == "passport" or classified.get("type") == "passport":
            vault_type = "photo"
            classified["type"] = "photo"
    document = storage.add_document(
        vault_type,
        classified.get("summary") or vault_type,
        str(path),
        valid_until=classified.get("expiry_date"),
        issue_date=classified.get("issue_date"),
        classified_as=classified.get("type"),
        summary=classified.get("summary"),
        reference_number=reference_number,
    )
    siblings = [
        item for item in storage.list_documents()
        if item.get("id") != document["id"]
        and not item.get("replaced")
        and item.get("type") == vault_type
        and item.get("reference_number") == document.get("reference_number")
    ]
    pool = siblings + [document]
    newest = max(pool, key=_freshness)
    for item in pool:
        if item["id"] == newest["id"]:
            continue
        if item.get("type") == "passport" and (_is_image(path) or vault_type == "photo"):
            continue
        storage.update_document(item["id"], replaced=True)
        if item["id"] == document["id"]:
            document["replaced"] = True
    return document


def _freshness(document):
    issued = knowledge.parse_date(document.get("issue_date"))
    issued_ord = issued.toordinal() if issued else 0
    return (issued_ord, document.get("uploaded_at") or "")


def _match_step(text):
    lowered = text.lower()
    if "anmeldebescheinigung" in lowered:
        return "eu_registration"
    if "verlänger" in lowered and "aufenthalt" in lowered:
        return "residence_permit_renewal"
    if "meldebestätigung" in lowered or ("wohnsitz" in lowered and "anmeld" in lowered):
        return "meldezettel"
    if "krankenversicherung" in lowered and "aufenthalt" not in lowered:
        return "health_insurance"
    return None


def _attach_letter(letter):
    key = _match_step(letter.get("raw_text") or "")
    if key and not any(step.get("id") == key for step in storage.get_plan().get("steps") or []):
        knowledge.add_step(key)
    with storage.edit_plan() as plan:
        step = None
        if key:
            for item in plan.get("steps") or []:
                if item.get("id") == key:
                    step = item
                    break
        if step is None:
            step = _custom_step(plan, letter)
        step["letter_id"] = letter["id"]
        if letter.get("reference_number") and not step.get("case_id"):
            step["case_id"] = letter["reference_number"]
        letter_deadline = knowledge.parse_date(letter.get("deadline"))
        current = knowledge.parse_date(step.get("deadline"))
        if letter_deadline and (current is None or letter_deadline < current):
            step["deadline"] = letter_deadline.isoformat()
        for doc_type in letter.get("required_documents") or []:
            if doc_type not in (step.get("documents") or []):
                step.setdefault("documents", []).append(doc_type)
        knowledge.apply_auto_rules(plan)
        return step


def _custom_step(plan, letter):
    step_id = "letter-" + letter["id"]
    for item in plan.setdefault("steps", []):
        if item.get("id") == step_id:
            return item
    step = {
        "id": step_id,
        "title": (letter.get("sender") or "Office") + " letter",
        "why": letter.get("what_they_want") or "",
        "status": "open",
        "done_by": None,
        "deadline": letter.get("deadline"),
        "deadline_rule": "The date written in the letter.",
        "documents": list(letter.get("required_documents") or []),
        "documents_have": [],
        "documents_missing": list(letter.get("required_documents") or []),
        "warnings": [],
        "waiting_question": None,
        "requested_documents": [],
        "case_id": letter.get("reference_number"),
        "note": None,
        "office": None,
        "sources": [],
        "real_world": True,
        "letter_id": letter["id"],
    }
    plan["steps"].append(step)
    return step


def _coverage(requested):
    have = []
    missing = []
    vault = [doc for doc in storage.list_documents() if not doc.get("replaced")]
    for doc_type in requested:
        if any(doc.get("type") == doc_type for doc in vault):
            have.append(doc_type)
        else:
            missing.append(doc_type)
    return have, missing


def _reply(letter, have, missing):
    lines = [letter.get("what_they_want") or ""]
    if letter.get("deadline"):
        lines.append("Deadline: " + letter["deadline"] + ".")
    else:
        lines.append("No deadline is written in the letter.")
    if have:
        lines.append("Already in the vault: " + ", ".join(have) + ".")
    else:
        lines.append("Already in the vault: none of the requested documents.")
    if missing:
        lines.append("Still missing: " + ", ".join(missing) + ".")
    else:
        lines.append("Nothing they asked for is missing.")
    if letter.get("reply_emails"):
        lines.append("Reply address from the letter: " + ", ".join(letter["reply_emails"]) + ".")
    else:
        lines.append("No email address is printed in the letter.")
    return "\n".join(line for line in lines if line)


def receive_file(path):
    read = read_file(path)
    if not read.get("ok"):
        return read
    text = read.get("text") or ""
    if _is_image(read["path"]) and photo_is_unclear(text):
        return {"ok": False, "error": UNREADABLE_PHOTO, "reply": UNREADABLE_PHOTO}
    classified = classify_document(text)
    if _is_image(read["path"]):
        classified["type"] = image_type(read["path"], text)
        if classified["type"] == "photo" and not classified.get("summary"):
            classified["summary"] = "Photo"
    vault_type = VAULT_TYPES.get(classified["type"], "other")
    fields = _letter_fields(text) if classified["type"] == "official_letter" else None
    reference = fields.get("reference_number") if fields else None
    document = _store_vault(read["path"], classified, vault_type, reference)
    if classified["type"] != "official_letter":
        return {
            "ok": True,
            **classified,
            "vault_id": document["id"],
            "replaced": bool(document.get("replaced")),
            "reply": classified["summary"],
        }
    letter_id = _letter_id(fields) or document["id"]
    duplicate = storage.get_letter(letter_id) is not None
    letter = storage.save_letter({
        "id": letter_id,
        "sender": fields["sender"],
        "date": fields["letter_date"],
        "letter_date": fields["letter_date"],
        "reference_number": fields["reference_number"],
        "what_they_want": fields["what_they_want"],
        "summary": fields["what_they_want"],
        "deadline": fields["deadline"],
        "required_documents": fields["required_documents"],
        "reply_emails": fields["reply_emails"],
        "raw_text": fields["raw_text"],
        "text": fields["raw_text"],
        "file_path": read["path"],
    })
    step = _attach_letter(letter)
    have, missing = _coverage(fields["required_documents"])
    return {
        "ok": True,
        "type": "official_letter",
        "sender": fields["sender"],
        "name": classified["name"],
        "issue_date": classified["issue_date"],
        "expiry_date": classified["expiry_date"],
        "summary": classified["summary"],
        "deadline": fields["deadline"],
        "reference_number": fields["reference_number"],
        "requested_documents": fields["required_documents"],
        "reply_emails": fields["reply_emails"],
        "duplicate": duplicate,
        "step_id": step.get("id"),
        "have": have,
        "missing": missing,
        "reply": _reply(fields, have, missing),
        "vault_id": document["id"],
    }
