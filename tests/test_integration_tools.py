"""The new tools are wired into the agent and the upload pipeline. No network, no LLM."""

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from agent import brain
from agent import config
from agent import pipeline
from agent import storage
from agent import tools

ROOT = Path(__file__).resolve().parent.parent / "demo_people"
OLENA = ROOT / "1_Olena_nonEU_student"


@pytest.fixture
def data_dir():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    try:
        yield Path(folder.name)
    finally:
        config.DATA_DIR = previous
        folder.cleanup()


def _seed_olena(data_dir, with_contract=True):
    storage.save_profile(json.loads((OLENA / "profile.json").read_text(encoding="utf-8")))
    if with_contract:
        contract = data_dir / "rental_contract.pdf"
        shutil.copy(OLENA / "already_in_vault" / "rental_contract.pdf", contract)
        storage.add_document("rental_contract", "Mietvertrag", str(contract))


def test_new_tools_are_registered_once():
    names = [t["function"]["name"] for t in tools.TOOLS]
    for name in ("build_timeline", "check_rent", "check_authenticity", "draft_extension_request"):
        assert names.count(name) == 1, name
    assert len(names) == len(set(names))


def test_build_timeline_tool_writes_calendar(data_dir):
    _seed_olena(data_dir)
    result = tools.run_tool("build_timeline", {})
    assert Path(result["ics_path"]).exists()
    assert Path(result["ics_path"]).parent == data_dir / "output"
    kinds = {e["kind"] for e in result["events"]}
    assert "renewal_deadline" in kinds
    assert result["summary_text"].startswith("Your next steps:")


def test_check_rent_tool_reads_the_vault_contract(data_dir):
    _seed_olena(data_dir)
    result = tools.run_tool("check_rent", {"building": "neubau"})
    assert result["richtwert_applies"] is False
    assert result["rent_per_m2"] == round(410 / 34, 2)


def test_check_rent_without_contract_asks_for_it(data_dir):
    _seed_olena(data_dir, with_contract=False)
    result = tools.run_tool("check_rent", {})
    assert "rental contract" in result["summary_text"]


def test_check_authenticity_tool():
    result = tools.run_tool("check_authenticity", {"text": "Zahlen Sie sofort mit Paysafecard an MA 35."})
    assert result["verdict"] == "likely_scam"


def test_scam_upload_stops_before_anything_is_saved(data_dir):
    _seed_olena(data_dir, with_contract=False)
    scam = data_dir / "scam.pdf"
    shutil.copy(ROOT / "2_Lukas_EU_student" / "letter_SCAM_FinanzOnline_Rueckerstattung.pdf", scam)
    calls = {"n": 0}
    original = brain.llm_call

    def fake_llm(messages, tool_defs=None):
        calls["n"] += 1
        return {"content": "should not be called"}

    brain.llm_call = fake_llm
    try:
        result = pipeline.handle_upload(str(scam))
    finally:
        brain.llm_call = original
    assert result["type"] == "suspected_scam"
    assert result["draft"] is None and result["pack"] is None
    assert storage.list_letters() == []
    assert calls["n"] == 0
    assert "did not pay" in result["reply"]


@pytest.mark.parametrize("rel", [
    "1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf",
    "1_Olena_nonEU_student/letter_Universitaet_Fortsetzung.pdf",
    "2_Lukas_EU_student/letter_Strafverfuegung_Parken.pdf",
    "2_Lukas_EU_student/letter_Finanzamt_Bescheid_Gutschrift.pdf",
    "3_Priya_just_arrived/letter_OEGK_Mahnung.pdf",
    "3_Priya_just_arrived/letter_OBS_ORF_Beitrag.pdf",
])
def test_real_letters_pass_the_scam_gate(rel):
    assert pipeline._scam_warning(str(ROOT / rel)) is None
