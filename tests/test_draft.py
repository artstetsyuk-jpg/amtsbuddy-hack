"""German email drafts. IMAP is faked. No network, and nothing sends mail."""

import inspect
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import config
from agent import gmail
from agent import storage
from agent import tools

LETTER = "demo_people/1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf"
RENTAL = "demo_people/1_Olena_nonEU_student/already_in_vault/rental_contract.pdf"
PASSPORT = "demo_people/1_Olena_nonEU_student/already_in_vault/passport.pdf"


def _temporary_data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def test_no_send_path():
    source = inspect.getsource(gmail)
    assert "smtplib" not in source
    assert "smtp.gmail.com" not in source
    assert "sendmail" not in source
    assert "send_message" not in source
    assert "imap.append" in source


def test_olena_draft_has_no_recipient_and_only_vault_files():
    folder, previous = _temporary_data()
    saved = {}

    def fake_append(raw):
        saved["raw"] = raw
        return {"ok": True, "folder": gmail.DRAFTS_FOLDER}

    original = gmail._append_draft
    original_drop = gmail._drop_older_drafts
    gmail._append_draft = fake_append
    gmail._drop_older_drafts = lambda case_number: None
    try:
        storage.save_profile({
            "first_name": "Olena",
            "last_name": "Kovalenko",
            "date_of_birth": "14.03.2004",
            "address_street": "Seestadtstraße 27/3/12",
            "address_zip": "1220",
        })
        tools.build_plan(
            citizenship="non_eu",
            role="student",
            move_in_date="2025-09-20",
            permit_valid_until="2027-03-15",
            address_street="Seestadtstraße 27/3/12",
            address_zip="1220",
            already_done=["meldezettel"],
        )
        tools.run_tool("receive_file", {"path": LETTER})
        storage.add_document("rental_contract", "Mietvertrag", RENTAL)
        storage.add_document("passport", "Reisepass", PASSPORT)
        result = tools.run_tool("draft_email", {
            "step_id": "residence_permit_renewal",
            "purpose": "Nachreichung von Unterlagen",
        })
        assert result["ok"] is True
        assert "MA35-9/2814467-2026" in result["subject"]
        assert result["to"] == ""
        assert result["attachments"] == ["rental_contract"]
        assert "passport" not in result["attachments"]
        assert "study_success" in result["missing"]
        assert "health_insurance" in result["missing"]
        assert "enrolment_confirmation" in result["missing"]
        assert "financial_proof" in result["missing"]
        assert "Sehr geehrte Damen und Herren" in result["body"]
        assert "Mit freundlichen Grüßen" in result["body"]
        assert "Olena Kovalenko" in result["body"]
        assert "14.03.2004" in result["body"]
        assert "Seestadtstraße 27/3/12" in result["body"]
        assert "Mietvertrag" in result["body"]
        assert "Studienerfolgsnachweis" not in result["body"]
        assert "The To field is empty" in result["reply"]
        assert "Proof of study progress" in result["reply"]
        assert "Rental contract" in result["reply"]
        assert result["reply"].rstrip().endswith("The draft is in Gmail. Review it and press send yourself.")
        raw = saved["raw"].decode("utf-8", errors="replace")
        assert "MA35-9/2814467-2026" in raw
        assert "X-AmtsBuddy: 1" in raw
        assert "rental_contract.pdf" in raw
        assert "passport.pdf" not in raw
        assert "\nTo:" not in raw
    finally:
        gmail._append_draft = original
        gmail._drop_older_drafts = original_drop
        _restore(folder, previous)


if __name__ == "__main__":
    test_no_send_path()
    test_olena_draft_has_no_recipient_and_only_vault_files()
    print("OK: German draft, empty To, vault attachments only, nothing sent")
