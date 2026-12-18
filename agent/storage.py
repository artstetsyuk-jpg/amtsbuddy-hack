"""JSON storage. Every write takes the same lock and is atomic."""

import copy
import json
import os
import tempfile
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime

from agent import config

LOCK = threading.RLock()

_FILES = {
    "profile": "profile.json",
    "vault": "vault.json",
    "plan": "plan.json",
    "letters": "letters.json",
    "chat": "chat.json",
    "state": "state.json",
    "activity": "activity.json",
}


def _path(name):
    return config.DATA_DIR / _FILES[name]


def _now():
    return datetime.now(config.TZ).isoformat(timespec="seconds")


def _load(name, default):
    path = _path(name)
    if not path.exists():
        return copy.deepcopy(default)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _save(name, data):
    """Write JSON via a temp file in the same folder, then os.replace."""
    path = _path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def get_profile():
    with LOCK:
        return _load("profile", {})


def save_profile(profile):
    with LOCK:
        _save("profile", profile)
        return profile


def list_documents():
    with LOCK:
        return _load("vault", [])


def add_document(
    doc_type,
    title,
    file_path,
    valid_until=None,
    address=None,
    doc_id=None,
    issue_date=None,
    classified_as=None,
    summary=None,
    replaced=False,
    reference_number=None,
):
    document = {
        "id": doc_id or uuid.uuid4().hex,
        "type": doc_type,
        "title": title,
        "file_path": file_path,
        "valid_until": valid_until,
        "address": address,
        "uploaded_at": _now(),
        "replaced": replaced,
    }
    if issue_date:
        document["issue_date"] = issue_date
    if classified_as:
        document["classified_as"] = classified_as
    if summary:
        document["summary"] = summary
    if reference_number:
        document["reference_number"] = reference_number
    with LOCK:
        documents = _load("vault", [])
        documents.append(document)
        _save("vault", documents)
    return document


def update_document(doc_id, **changes):
    with LOCK:
        documents = _load("vault", [])
        for document in documents:
            if document.get("id") == doc_id:
                document.update(changes)
                _save("vault", documents)
                return document
    return None


def delete_document(doc_id):
    with LOCK:
        documents = _load("vault", [])
        kept = [doc for doc in documents if doc.get("id") != doc_id]
        removed = len(kept) != len(documents)
        if removed:
            _save("vault", kept)
    return removed


def get_plan():
    with LOCK:
        return _load("plan", {"steps": []})


@contextmanager
def edit_plan():
    """Load the plan, let the caller change it, then save it. Lock is held the whole time
    so two threads cannot overwrite each other's steps."""
    with LOCK:
        plan = _load("plan", {"steps": []})
        yield plan
        _save("plan", plan)


def list_letters():
    with LOCK:
        return _load("letters", [])


def get_letter(letter_id):
    with LOCK:
        for letter in _load("letters", []):
            if letter.get("id") == letter_id:
                return letter
    return None


def save_letter(letter):
    letter = dict(letter)
    letter.setdefault("id", uuid.uuid4().hex)
    with LOCK:
        letters = _load("letters", [])
        for index, existing in enumerate(letters):
            if existing.get("id") == letter["id"]:
                letters[index] = letter
                break
        else:
            letters.append(letter)
        _save("letters", letters)
    return letter


def delete_letter(letter_id):
    with LOCK:
        letters = _load("letters", [])
        kept = [letter for letter in letters if letter.get("id") != letter_id]
        removed = len(kept) != len(letters)
        if removed:
            _save("letters", kept)
    return removed


def append_message(message):
    message = dict(message)
    message.setdefault("at", _now())
    with LOCK:
        history = _load("chat", [])
        history.append(message)
        _save("chat", history)
    return message


def replace_last_assistant(content):
    """Replace the latest assistant message. Used when an explanation is discarded."""
    with LOCK:
        history = _load("chat", [])
        for message in reversed(history):
            if message.get("role") == "assistant":
                message["content"] = content
                _save("chat", history)
                return message
    return None


def last_messages(n):
    with LOCK:
        history = _load("chat", [])
    return history[-n:] if n else []


def get_state():
    with LOCK:
        return _load("state", {})


def update_state(**changes):
    """Change only the keys passed in. Other keys stay as they are."""
    with LOCK:
        state = _load("state", {})
        state.update(changes)
        _save("state", state)
    return state


def append_activity(entry):
    if isinstance(entry, str):
        entry = {"text": entry}
    else:
        entry = dict(entry)
    entry.setdefault("at", _now())
    with LOCK:
        log = _load("activity", [])
        log.append(entry)
        _save("activity", log)
    return entry


def last_activity(n):
    with LOCK:
        log = _load("activity", [])
    return log[-n:] if n else []
