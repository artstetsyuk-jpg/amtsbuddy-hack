"""System prompt and the per-turn snapshot sent to the model."""

import json
from datetime import datetime

from agent import config
from agent import storage

_PROMPT_PATH = config.BASE_DIR / "docs" / "system_prompt.txt"
SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


def _letter_text(letter):
    return letter.get("text") or letter.get("raw_text") or letter.get("body") or ""


def _reply_emails(letter):
    """Keep only addresses that are literally written in the letter."""
    text = _letter_text(letter)
    kept = []
    for address in letter.get("reply_emails") or []:
        if address and address in text:
            kept.append(address)
    return kept


def _linked_letter(step, letters_by_id):
    letter = None
    letter_id = step.get("letter_id")
    if letter_id:
        letter = letters_by_id.get(letter_id)
    embedded = step.get("letter")
    if letter is None and isinstance(embedded, dict):
        letter = embedded
    if not letter:
        return None
    return {
        "reference_number": letter.get("reference_number"),
        "letter_date": letter.get("letter_date"),
        "reply_emails": _reply_emails(letter),
    }


def build_context():
    """Short snapshot of today, the profile, the plan and the vault."""
    letters_by_id = {letter.get("id"): letter for letter in storage.list_letters()}
    steps = []
    for step in storage.get_plan().get("steps", []):
        steps.append({
            "id": step.get("id"),
            "title": step.get("title"),
            "status": step.get("status"),
            "deadline": step.get("deadline"),
            "documents_have": step.get("documents_have") or [],
            "documents_missing": step.get("documents_missing") or [],
            "waiting_question": step.get("waiting_question"),
            "letter": _linked_letter(step, letters_by_id),
        })
    vault = []
    for doc in storage.list_documents():
        vault.append({
            "id": doc.get("id"),
            "type": doc.get("type"),
            "title": doc.get("title"),
            "file_path": doc.get("file_path"),
            "valid_until": doc.get("valid_until"),
            "address": doc.get("address"),
        })
    snapshot = {
        "today": datetime.now(config.TZ).date().isoformat(),
        "profile": storage.get_profile(),
        "plan": steps,
        "vault": vault,
    }
    return json.dumps(snapshot, ensure_ascii=False)
