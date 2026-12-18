"""Other offices stay off the MA 35 check. No network."""

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app
from agent import brain
from agent import config
from agent import storage
from agent.pipeline import handle_upload

ROOT = Path(__file__).resolve().parent.parent / "demo_people"
PARKING = ROOT / "2_Lukas_EU_student" / "letter_Strafverfuegung_Parken.pdf"
TAX = ROOT / "2_Lukas_EU_student" / "letter_Finanzamt_Bescheid_Gutschrift.pdf"
OEGK = ROOT / "3_Priya_just_arrived" / "letter_OEGK_Mahnung.pdf"
OBS = ROOT / "3_Priya_just_arrived" / "letter_OBS_ORF_Beitrag.pdf"
MA35 = ROOT / "1_Olena_nonEU_student" / "letter_MA35_Nachreichung.pdf"
FIXED = ROOT / "1_Olena_nonEU_student" / "fix_during_demo" / "financial_proof.pdf"


def _echo(messages, tool_defs=None):
    event = ""
    for message in reversed(messages):
        if message.get("role") == "user":
            event = message.get("content") or ""
            break
    return {"content": event.split("\n\n")[-1]}


def _use_temp_data():
    folder = tempfile.TemporaryDirectory()
    previous = (config.DATA_DIR, config.OUTPUT_DIR)
    root = Path(folder.name)
    config.DATA_DIR = root
    config.OUTPUT_DIR = root / "output"
    config.OUTPUT_DIR.mkdir()
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR, config.OUTPUT_DIR = previous
    folder.cleanup()


def test_other_letters_skip_the_residence_check_and_olena_still_turns_green():
    folder, previous = _use_temp_data()
    original = brain.llm_call
    brain.llm_call = _echo
    try:
        app._load_olena()
        for path in (PARKING, TAX, OEGK):
            result = handle_upload(str(path))
            assert "1820.96" not in result["reply"]
            assert "1,820.96" not in result["reply"]
            assert result["preflight"] is None
            assert "pre-flight" not in result["reply"].lower()

        shown = app._decorate({
            "profile": storage.get_profile(),
            "steps": (storage.get_plan() or {}).get("steps") or [],
            "letters": storage.list_letters(),
            "messages": [],
        })
        assert shown["preflight"] is None
        assert shown["mail"] is None

        red = handle_upload(str(MA35))
        assert red["preflight"]["status"] == "red"
        assert "1820.96" in red["reply"]
        visible = app._decorate({
            "profile": storage.get_profile(),
            "steps": (storage.get_plan() or {}).get("steps") or [],
            "letters": storage.list_letters(),
            "messages": [],
        })
        assert visible["preflight"]["status"] == "red"
        saved_check = storage.get_state().get("last_preflight")
        saved_draft = storage.get_state().get("last_draft")

        again = handle_upload(str(OBS))
        assert "1820.96" not in again["reply"]
        assert again["preflight"] is None
        assert storage.get_state().get("last_preflight") == saved_check
        assert storage.get_state().get("last_draft") == saved_draft
        hidden = app._decorate({
            "profile": storage.get_profile(),
            "steps": (storage.get_plan() or {}).get("steps") or [],
            "letters": storage.list_letters(),
            "messages": [],
        })
        assert hidden["preflight"] is None

        green = handle_upload(str(FIXED))
        assert green["preflight"]["status"] == "green"
        assert "1820.96" not in green["reply"]
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def test_close_reply_does_not_repeat_a_named_problem():
    red = {
        "status": "red",
        "blocking": [{"fix": "Add 1820.96 € so the balance covers the minimum."}],
    }
    named = brain._close_reply(
        "You are short by 1820.96 €.",
        [("run_preflight", red)],
    )
    assert "Fix these first" not in named
    assert "pre-flight" not in named.lower()

    added = brain._close_reply(
        "I looked at the documents.",
        [("run_preflight", red)],
    )
    assert "Fix these first" in added
    assert "1820.96" in added
    assert "pre-flight" not in added.lower()

    hidden = brain._close_reply("Pre-flight is red.", [])
    assert "pre-flight" not in hidden.lower()
    assert "document check" in hidden.lower()
