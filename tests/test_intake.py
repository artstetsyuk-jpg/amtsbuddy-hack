"""Letter intake from Olena's MA 35 PDF. No network."""

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import config
from agent import intake
from agent import storage
from agent import tools

LETTER = Path("demo_people/1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf")
REQUESTED = {
    "enrolment_confirmation",
    "study_success",
    "health_insurance",
    "financial_proof",
    "rental_contract",
}


def _temporary_data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def test_olena_ma35_letter_links_to_renewal():
    folder, previous = _temporary_data()
    try:
        tools.build_plan(
            citizenship="non_eu",
            role="student",
            move_in_date="2025-09-20",
            permit_valid_until="2027-03-15",
            address_street="Seestadtstraße 27/3/12",
            address_zip="1220",
            already_done=["meldezettel"],
        )
        result = tools.run_tool("receive_file", {"path": str(LETTER)})
        assert result["ok"] is True
        assert result["type"] == "official_letter"
        assert result["sender"] == "MA 35"
        assert result["deadline"] == "2026-12-22"
        assert set(result["requested_documents"]) == REQUESTED
        assert result["duplicate"] is False
        text = storage.list_letters()[0]["raw_text"]
        assert result["reply_emails"] == []
        assert all(address in text for address in result["reply_emails"])
        assert "No email address is printed" in result["reply"]
        assert "2026-12-22" in result["reply"]
        assert "Still missing" in result["reply"]
        for doc_type in REQUESTED:
            assert doc_type in result["missing"]

        steps = tools.get_plan()["steps"]
        assert len(steps) == 5
        renewal = next(step for step in steps if step["id"] == "residence_permit_renewal")
        assert renewal["letter_id"]
        assert renewal["deadline"] == "2026-12-22"
        assert renewal["case_id"] == "MA35-9/2814467-2026"
        for doc_type in REQUESTED:
            assert doc_type in renewal["documents"]

        again = intake.receive_file(LETTER)
        assert again["duplicate"] is True
        assert len(storage.list_letters()) == 1
        active = [
            doc for doc in storage.list_documents()
            if doc.get("type") == "official_letter" and not doc.get("replaced")
        ]
        assert len(active) == 1
        assert len(tools.get_plan()["steps"]) == 5
    finally:
        _restore(folder, previous)


def test_image_is_sent_as_an_image():
    folder, previous = _temporary_data()
    try:
        folder_path = Path(folder.name)
        png = folder_path / "scan.png"
        png.write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
            "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
        ))
        message = intake.image_message(png)
        image = message["content"][1]["image_url"]["url"]
        assert image.startswith("data:image/png;base64,")
        called = {}

        def fake_llm(messages, tool_defs=None):
            called["tools"] = tool_defs
            called["url"] = messages[0]["content"][1]["image_url"]["url"]
            return {"content": "photo"}

        from agent import brain
        original = brain.llm_call
        brain.llm_call = fake_llm
        try:
            read = intake.read_file(png)
            stored = intake.receive_file(png)
        finally:
            brain.llm_call = original
        assert called["tools"] is None
        assert called["url"].startswith("data:image/png;base64,")
        assert read["kind"] == "image"
        assert read["text"] == "photo"
        assert stored["type"] == "photo"
        assert intake.image_type("scan.png", "Reisepass Nr. FX000001") == "photo"
    finally:
        _restore(folder, previous)


def _expected_type(path):
    stem = path.stem.lower()
    if stem.startswith("letter"):
        return "official_letter"
    return {
        "meldezettel_form": "meldezettel",
        "meldezettel": "meldebestaetigung",
        "health_insurance": "insurance",
        "enrolment_confirmation": "enrollment",
        "study_success": "study_success",
        "financial_proof": "bank",
        "rental_contract": "rental_contract",
        "residence_permit": "residence_permit",
        "passport": "passport",
    }[stem]


def test_photo_never_replaces_a_passport():
    folder, previous = _temporary_data()
    try:
        from agent import brain
        storage.add_document("passport", "Passport", "passport.pdf", valid_until="2030-01-01")
        jpg = Path(folder.name) / "passport_photo.jpg"
        jpg.write_bytes(bytes.fromhex("ffd8ffe00000ffd9"))
        calls = {"n": 0}

        def fake_llm(*args, **kwargs):
            calls["n"] += 1
            return {"content": "passport"}

        original = brain.llm_call
        brain.llm_call = fake_llm
        try:
            stored = intake.receive_file(jpg)
        finally:
            brain.llm_call = original
        assert calls["n"] == 1
        assert stored["type"] == "photo"
        active = [doc for doc in storage.list_documents() if not doc.get("replaced")]
        assert any(doc.get("type") == "passport" for doc in active)
        assert any(doc.get("type") == "photo" and doc.get("file_path", "").endswith("passport_photo.jpg") for doc in active)
        blank = Path(folder.name) / "scan.png"
        blank.write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
            "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
        ))
        assert intake.receive_file(blank)["type"] == "photo"
    finally:
        _restore(folder, previous)


def test_every_demo_pdf_matches_its_file_name():
    root = Path("demo_people")
    pdfs = sorted(root.rglob("*.pdf"))
    assert pdfs
    for path in pdfs:
        read = intake.read_file(path)
        assert read["ok"], path
        found = intake.classify_document(read["text"])["type"]
        assert found == _expected_type(path), f"{path}: {found}"


if __name__ == "__main__":
    test_olena_ma35_letter_links_to_renewal()
    test_image_is_sent_as_an_image()
    test_photo_never_replaces_a_passport()
    test_every_demo_pdf_matches_its_file_name()
    print("OK: MA 35 letter linked once, no invented email")
