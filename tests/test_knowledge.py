"""Vienna plan rules. No network."""

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import config
from agent import storage
from agent import tools


def _temporary_data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def _olena(**overrides):
    values = {
        "citizenship": "non_eu",
        "role": "student",
        "move_in_date": "2025-09-20",
        "permit_valid_until": "2027-03-15",
        "address_street": "Seestadtstraße 27/3/12",
        "address_zip": "1220",
        "already_done": [],
    }
    values.update(overrides)
    return tools.build_plan(**values)


def test_olena_plan_has_the_five_steps():
    folder, previous = _temporary_data()
    try:
        result = _olena(already_done=["meldezettel"])
        ids = [step["id"] for step in result["steps"]]
        assert ids == [
            "meldezettel",
            "health_insurance",
            "residence_permit_renewal",
            "bank_account",
            "tuition_fee",
        ]
        by_id = {step["id"]: step for step in result["steps"]}
        assert "eu_registration" not in by_id
        assert by_id["residence_permit_renewal"]["deadline"] == "2027-03-15"
        assert by_id["meldezettel"]["status"] == "done"
        assert by_id["meldezettel"]["done_by"] == "person"
        office = tools.find_office("residence_permit_renewal")
        assert office["district"] == 22
        assert "Dresdner Straße 93" in office["address"]
        assert office["maps"].startswith("https://www.google.com/maps/search/")
        assert office["opening_hours"]
        assert office["sources"]
    finally:
        _restore(folder, previous)


def test_agent_cannot_mark_bank_account_done():
    folder, previous = _temporary_data()
    try:
        _olena()
        refused = tools.run_tool("update_step", {"step_id": "bank_account", "status": "done"})
        assert refused["ok"] is False
        submitted = tools.update_step("bank_account", status="submitted")
        assert submitted["ok"] is False
        status = next(step["status"] for step in tools.get_plan()["steps"] if step["id"] == "bank_account")
        assert status != "done"
        assert status != "submitted"
        storage.add_document("passport", "Passport", "passport.pdf", valid_until="2030-01-01")
        storage.add_document(
            "meldezettel",
            "Meldebestätigung",
            "melde.pdf",
            address="Seestadtstraße 27/3/12, 1220 Wien",
        )
        checked = tools.check_documents("bank_account")
        assert checked["status"] == "docs_ready"
        assert checked["missing"] == []
        bank = next(step for step in tools.get_plan()["steps"] if step["id"] == "bank_account")
        assert bank["status"] == "docs_ready"
    finally:
        _restore(folder, previous)


def test_meldebestatigung_completes_registration():
    folder, previous = _temporary_data()
    try:
        _olena()
        before = tools.check_documents("meldezettel")
        assert before["status"] != "done"
        assert "meldezettel_form" in before["missing"]
        storage.add_document(
            "meldezettel",
            "Meldebestätigung",
            "melde.pdf",
            address="Seestadtstraße 27/3/12, 1220 Wien",
            valid_until="2030-01-01",
        )
        checked = tools.check_documents("meldezettel")
        assert checked["status"] == "done"
        assert checked["missing"] == []
        step = next(item for item in tools.get_plan()["steps"] if item["id"] == "meldezettel")
        assert step["status"] == "done"
    finally:
        _restore(folder, previous)


def test_eu_student_uses_arndtstrasse():
    folder, previous = _temporary_data()
    try:
        result = tools.build_plan(
            citizenship="eu",
            role="student",
            move_in_date="01.10.2026",
            permit_valid_until="",
            address_street="Wiedner Hauptstraße 40/8",
            address_zip="1040",
            already_done=[],
        )
        ids = [step["id"] for step in result["steps"]]
        assert "eu_registration" in ids
        assert "residence_permit_renewal" not in ids
        registration = next(step for step in result["steps"] if step["id"] == "eu_registration")
        assert registration["deadline"] == "2027-02-01"
        office = tools.find_office("eu_registration")
        assert office["district"] == 4
        assert "Arndtstraße 65-67" in office["address"]
    finally:
        _restore(folder, previous)


def test_expiring_document_is_kept_with_a_warning():
    folder, previous = _temporary_data()
    try:
        _olena()
        storage.add_document("passport", "Passport", "passport.pdf", valid_until="2027-01-01")
        checked = tools.check_documents("residence_permit_renewal")
        assert "passport" in checked["have"]
        assert checked["warnings"]
        assert "2027-01-01" in checked["warnings"][0]["warning"]
        assert "2027-03-15" in checked["warnings"][0]["warning"]
    finally:
        _restore(folder, previous)


def test_add_id_austria_step():
    folder, previous = _temporary_data()
    try:
        _olena()
        added = tools.run_tool("add_step", {"key": "id_austria"})
        assert added["ok"] is True
        step = added["step"]
        assert step["documents"] == ["passport", "photo"]
        assert step["office"]["stations"]
        assert len(step["office"]["stations"]) == 13
        assert "Donaustadt" not in step["office"]["stations"]
        assert step["office"]["nearest"] == "Floridsdorf"
        assert step["sources"]
        rules = tools.lookup_rules("id austria")
        assert rules["ok"] is True
        assert rules["sources"]
    finally:
        _restore(folder, previous)


if __name__ == "__main__":
    test_olena_plan_has_the_five_steps()
    test_agent_cannot_mark_bank_account_done()
    test_meldebestatigung_completes_registration()
    test_eu_student_uses_arndtstrasse()
    test_expiring_document_is_kept_with_a_warning()
    test_add_id_austria_step()
    print("OK: Olena has 5 steps, bank cannot be closed, Meldebestätigung completes registration")
