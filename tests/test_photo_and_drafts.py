"""Photo reading and one Gmail draft per case. Fake AI and fake IMAP. No network."""

import email
import imaplib
import sys
import tempfile
from email.message import EmailMessage
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import brain
from agent import config
from agent import gmail
from agent import intake
from agent import pipeline
from agent import storage

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)
LETTER = (
    "Magistratsabteilung 35\n"
    "Geschäftszahl: MA35-9/2814467-2026\n"
    "Wien, 04.12.2026\n"
    "Sehr geehrte Frau Olena Kovalenko,\n"
    "Aufforderung zur Nachreichung. Verlängerung der Aufenthaltsbewilligung Student.\n"
    "Bitte bis spätestens 22.12.2026.\n"
)


def _data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    intake._PHOTO_TEXT.clear()
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def test_same_photo_is_read_once_across_two_paths():
    folder, previous = _data()
    calls = {"n": 0}

    def fake_llm(messages, tool_defs=None):
        calls["n"] += 1
        return {"content": LETTER}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        first = Path(folder.name) / "scan.png"
        second = Path(folder.name) / "copy.png"
        first.write_bytes(PNG)
        second.write_bytes(PNG)
        warning = pipeline._scam_warning(first)
        stored = intake.receive_file(second)
        assert warning is None
        assert calls["n"] == 1
        assert stored["type"] == "official_letter"
        assert stored["reference_number"] == "MA35-9/2814467-2026"
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def test_scam_photo_is_stopped_before_it_is_saved():
    folder, previous = _data()
    scam = "FinanzOnline\nIBAN DE89 3704 0044 0532 0130 00\nBitte TAN und Passwort senden."

    def fake_llm(messages, tool_defs=None):
        return {"content": scam}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        photo = Path(folder.name) / "scam.png"
        photo.write_bytes(PNG)
        warning = pipeline._scam_warning(photo)
        assert warning["type"] == "suspected_scam"
        assert storage.list_letters() == []
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def test_unclear_photo_asks_for_a_sharper_one():
    folder, previous = _data()

    def fake_llm(messages, tool_defs=None):
        return {"content": "I cannot read this, it is too blurry."}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        photo = Path(folder.name) / "blur.png"
        photo.write_bytes(PNG)
        result = intake.receive_file(photo)
        assert result["ok"] is False
        assert result["reply"] == intake.UNREADABLE_PHOTO
        assert storage.list_documents() == []
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def test_portrait_stays_a_photo():
    folder, previous = _data()

    def fake_llm(messages, tool_defs=None):
        return {"content": "photo"}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        photo = Path(folder.name) / "face.png"
        photo.write_bytes(PNG)
        stored = intake.receive_file(photo)
        assert stored["type"] == "photo"
    finally:
        brain.llm_call = original
        _restore(folder, previous)


class _FakeImap:
    def __init__(self, messages):
        self.messages = messages
        self.deleted = []
        self.expunged = False
        self.selected = None

    def login(self, user, password):
        return "OK", []

    def select(self, folder):
        self.selected = folder
        return "OK", []

    def search(self, charset, *criteria):
        ids = []
        for index, message in enumerate(self.messages, start=1):
            if message["X-AmtsBuddy"] == "1":
                ids.append(str(index).encode())
        return "OK", [b" ".join(ids)]

    def fetch(self, msg_id, what):
        message = self.messages[int(msg_id) - 1]
        header = f"Subject: {message['Subject']}\nX-AmtsBuddy: {message['X-AmtsBuddy']}\n"
        return "OK", [(b"1", header.encode())]

    def store(self, msg_id, command, flags):
        self.deleted.append(int(msg_id))
        return "OK", []

    def expunge(self):
        self.expunged = True
        return "OK", []

    def logout(self):
        return "OK", []


def test_cleanup_failure_keeps_the_saved_draft(monkeypatch, caplog):
    monkeypatch.setattr(gmail, "_append_draft", lambda raw: {"ok": True, "folder": gmail.DRAFTS_FOLDER})

    def broken(case_number):
        raise RuntimeError("imap cleanup failed")

    monkeypatch.setattr(gmail, "_drop_older_drafts", broken)
    with caplog.at_level("ERROR"):
        saved = gmail.save_gmail_draft({
            "subject": "GZ MA35-9/2814467-2026 – Nachreichung",
            "body": "hello",
        })
    assert saved["ok"] is True
    assert "imap cleanup failed" in caplog.text


def test_only_our_older_draft_for_the_same_case_is_deleted(monkeypatch):
    older = EmailMessage()
    older["Subject"] = "GZ MA35-9/2814467-2026 – Nachreichung, Olena Kovalenko"
    older["X-AmtsBuddy"] = "1"
    other = EmailMessage()
    other["Subject"] = "Hello from a friend"
    other["X-AmtsBuddy"] = ""
    other_case = EmailMessage()
    other_case["Subject"] = "GZ OTHER-1 – something"
    other_case["X-AmtsBuddy"] = "1"
    newest = EmailMessage()
    newest["Subject"] = "GZ MA35-9/2814467-2026 – Nachreichung, Olena Kovalenko"
    newest["X-AmtsBuddy"] = "1"
    mailbox = _FakeImap([older, other, other_case, newest])
    monkeypatch.setattr(imaplib, "IMAP4_SSL", lambda host: mailbox)
    monkeypatch.setattr(config, "GMAIL_ADDRESS", "demo@example.com")
    monkeypatch.setattr(config, "GMAIL_APP_PASSWORD", "app-password")
    gmail._drop_older_drafts("MA35-9/2814467-2026")
    assert mailbox.selected == gmail.DRAFTS_FOLDER
    assert mailbox.deleted == [1]
    assert mailbox.expunged is True
    raw = older.as_bytes()
    assert email.message_from_bytes(raw)["X-AmtsBuddy"] == "1"
