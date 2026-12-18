"""Formal German drafts. Saved to Gmail Drafts over IMAP. Nothing here sends mail."""

import logging
import mimetypes
from email.message import EmailMessage
from pathlib import Path

from agent import config
from agent import knowledge
from agent import storage

DRAFTS_FOLDER = "[Gmail]/Drafts"
log = logging.getLogger(__name__)


def draft_email(step_id=None, letter_id=None, purpose="", extra_files=None):
    letter, step = _resolve(step_id, letter_id)
    if letter is None and step is None:
        return {"ok": False, "error": "No step or letter to draft from."}
    profile = storage.get_profile()
    name, dob, address = _person(profile)
    reference = (letter or {}).get("reference_number") or ""
    subject = _subject(reference, name, purpose)
    attached, missing = _attachments(letter, step)
    for extra in extra_files or []:
        path = Path(extra)
        if path.is_file():
            attached.append({
                "type": "submission_pack",
                "label": path.name,
                "english": "submission pack",
                "file_path": str(path),
            })
    body = _german_body(letter, name, dob, address, reference, purpose, attached)
    recipient = _recipient(letter, step)
    page = _office_page(step)
    draft = {
        "to": recipient,
        "subject": subject,
        "body": body,
        "attachments": attached,
        "missing": missing,
        "step_id": (step or {}).get("id"),
        "letter_id": (letter or {}).get("id"),
    }
    saved = save_gmail_draft(draft)
    summary = _summary(step, letter)
    reply = _reply(summary, attached, missing, recipient, page, saved)
    return {
        "ok": bool(saved.get("ok")),
        "to": recipient,
        "subject": subject,
        "body": body,
        "summary": summary,
        "attachments": [item["type"] for item in attached],
        "missing": [item["type"] for item in missing],
        "reply": reply,
        "saved": bool(saved.get("ok")),
        "error": saved.get("error"),
    }


def save_gmail_draft(draft):
    """APPEND the message to Gmail Drafts. Does not send it."""
    message = EmailMessage()
    if config.GMAIL_ADDRESS:
        message["From"] = config.GMAIL_ADDRESS
    if draft.get("to"):
        message["To"] = draft["to"]
    message["Subject"] = draft.get("subject") or ""
    message["X-AmtsBuddy"] = "1"
    message.set_content(draft.get("body") or "")
    for item in draft.get("attachments") or []:
        path = Path(item["file_path"])
        if not path.is_file():
            continue
        mime, _encoding = mimetypes.guess_type(path.name)
        maintype, subtype = (mime or "application/octet-stream").split("/", 1)
        message.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    saved = _append_draft(message.as_bytes())
    if saved.get("ok"):
        try:
            _drop_older_drafts(_case_number(draft.get("subject") or ""))
        except Exception:
            log.exception("could not remove the older draft")
    return saved


def _case_number(subject):
    if not subject.startswith("GZ "):
        return ""
    return subject[3:].split(" – ", 1)[0].strip()


def _drop_older_drafts(case_number):
    """After the new draft is saved, remove only our older draft for the same GZ."""
    if not case_number or not config.GMAIL_ADDRESS or not config.GMAIL_APP_PASSWORD:
        return
    import imaplib
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        imap.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        imap.select(DRAFTS_FOLDER)
        typ, data = imap.search(None, "HEADER", "X-AmtsBuddy", "1")
        ids = (data[0] or b"").split() if typ == "OK" and data else []
        ours = []
        for msg_id in ids:
            typ, fetched = imap.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (SUBJECT X-AMTSBUDDY)])")
            header = ""
            if fetched and isinstance(fetched[0], tuple) and fetched[0][1]:
                header = fetched[0][1].decode("utf-8", errors="replace")
            if "x-amtsbuddy" in header.lower() and case_number in header:
                ours.append(msg_id)
        for msg_id in ours[:-1]:
            imap.store(msg_id, "+FLAGS", "\\Deleted")
        if len(ours) > 1:
            imap.expunge()
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def _append_draft(raw):
    import imaplib
    if not config.GMAIL_ADDRESS or not config.GMAIL_APP_PASSWORD:
        return {"ok": False, "error": "Gmail is not configured."}
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        imap.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        imap.append(DRAFTS_FOLDER, "\\Draft", None, raw)
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    return {"ok": True, "folder": DRAFTS_FOLDER}


def _resolve(step_id, letter_id):
    plan = storage.get_plan()
    steps = plan.get("steps") or []
    if letter_id:
        letter = storage.get_letter(letter_id)
        step = next((item for item in steps if item.get("letter_id") == letter_id), None)
        return letter, step
    step = next((item for item in steps if item.get("id") == step_id), None)
    if not step:
        return None, None
    letter = storage.get_letter(step.get("letter_id")) if step.get("letter_id") else None
    return letter, step


def _person(profile):
    name = " ".join(
        part for part in (profile.get("first_name"), profile.get("last_name")) if part
    ).strip()
    dob = _german_date(profile.get("date_of_birth"))
    street = profile.get("address_street") or ""
    zip_code = str(profile.get("address_zip") or "")
    city = f"{zip_code} Wien" if zip_code else ""
    address = ", ".join(part for part in (street, city) if part)
    return name, dob, address


def _german_date(value):
    parsed = knowledge.parse_date(value)
    if not parsed:
        return ""
    return parsed.strftime("%d.%m.%Y")


def _subject(reference, name, purpose):
    purpose = (purpose or "").strip()
    if purpose.lower().startswith("betreff:"):
        purpose = purpose.split(":", 1)[1].strip()
    if reference:
        title = purpose or "Nachreichung von Unterlagen"
        subject = f"GZ {reference} – {title}"
    else:
        subject = purpose or "Unterlagen"
    if name and name not in subject:
        subject = f"{subject}, {name}"
    return subject


def _recipient(letter, step):
    text = ""
    if letter:
        text = letter.get("raw_text") or letter.get("text") or ""
    for address in (letter or {}).get("reply_emails") or []:
        if address and address in text:
            return address
    office = (step or {}).get("office") or {}
    stored = office.get("email") or ""
    if stored:
        return stored
    return ""


def _office_page(step):
    sources = ((step or {}).get("office") or {}).get("sources") or []
    if sources:
        return sources[0]
    return "https://www.wien.gv.at/"


def _attachments(letter, step):
    requested = list((letter or {}).get("required_documents") or (step or {}).get("documents") or [])
    vault = [doc for doc in storage.list_documents() if not doc.get("replaced")]
    attached = []
    missing = []
    seen = set()
    for doc_type in requested:
        if doc_type in seen:
            continue
        seen.add(doc_type)
        match = next((
            doc for doc in vault
            if doc.get("type") == doc_type and doc.get("file_path") and Path(doc["file_path"]).is_file()
        ), None)
        label = (knowledge.DOC_TYPES.get(doc_type) or {}).get("de") or doc_type
        english = (knowledge.DOC_TYPES.get(doc_type) or {}).get("en") or doc_type
        if match:
            attached.append({
                "type": doc_type,
                "label": label,
                "english": english,
                "file_path": match["file_path"],
            })
        else:
            missing.append({"type": doc_type, "label": label, "english": english})
    return attached, missing


def _german_body(letter, name, dob, address, reference, purpose, attached):
    letter_date = _german_date((letter or {}).get("letter_date"))
    lines = ["Sehr geehrte Damen und Herren,", ""]
    if letter_date and reference:
        lines.append(
            f"bezugnehmend auf Ihr Schreiben vom {letter_date} (GZ {reference}) "
            "übermittle ich Ihnen die vorliegenden Unterlagen zu meinem Antrag auf "
            "Verlängerung der Aufenthaltsbewilligung „Student“."
        )
    elif purpose:
        lines.append(purpose.strip())
    lines.append("")
    lines.append("Für Rückfragen stehe ich Ihnen gerne zur Verfügung.")
    if name or dob or address:
        lines.append("")
        if name:
            lines.append(name)
        if dob:
            lines.append(f"geb. {dob}")
        if address:
            lines.append(address)
    if attached:
        lines.append("")
        lines.append("Anlagen:")
        for item in attached:
            lines.append(f"- {item['label']}")
    lines.append("")
    lines.append("Mit freundlichen Grüßen")
    if name:
        lines.append(name)
    return "\n".join(lines)


def _summary(step, letter):
    sender = (letter or {}).get("sender") or "the office"
    title = (step or {}).get("title") or "your paperwork"
    return (
        f"Draft to {sender} about {title}.\n"
        "Nothing has been sent."
    )


def _reply(summary, attached, missing, recipient, page, saved):
    lines = [summary, ""]
    if attached:
        lines.append("Attached: " + ", ".join(item["english"] for item in attached) + ".")
    else:
        lines.append("Attached: none.")
    if missing:
        lines.append("Missing: " + ", ".join(item["english"] for item in missing) + ".")
    else:
        lines.append("Missing: none.")
    if not recipient:
        lines.append(
            "The To field is empty. No email address is printed in the letter "
            f"or stored for this office. Find the address on {page}."
        )
    if saved.get("ok"):
        lines.append("The draft is in Gmail. Review it and press send yourself.")
    else:
        lines.append("The draft was not saved to Gmail. Nothing was sent.")
    return "\n".join(lines)
