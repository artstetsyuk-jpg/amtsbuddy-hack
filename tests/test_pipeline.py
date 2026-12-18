"""Upload pipeline. No network."""

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import brain
from agent import config
from agent.pipeline import handle_upload


def test_failed_explanation_is_replaced_and_calls_the_model_once():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    note = Path(folder.name) / "note.txt"
    note.write_text("a note", encoding="utf-8")
    calls = {"n": 0}
    original = brain.llm_call

    def fake_llm(messages, tool_defs=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise brain.AIBusy("The AI did not answer in time. Everything done so far is saved.")
        return {"content": "The file is in the vault."}

    brain.llm_call = fake_llm
    try:
        failed = handle_upload(note)
        assert calls["n"] == 1
        reply = failed["reply"].lower()
        assert "did not answer" not in reply
        assert "busy" not in reply
        assert "everything done so far is saved" not in reply
        assert "pre-flight" not in reply

        again = Path(folder.name) / "again.txt"
        again.write_text("another note", encoding="utf-8")
        kept = handle_upload(again)
        assert calls["n"] == 2
        assert "The file is in the vault." in kept["reply"]
    finally:
        brain.llm_call = original
        config.DATA_DIR = previous
        folder.cleanup()


if __name__ == "__main__":
    test_failed_explanation_is_replaced_and_calls_the_model_once()
    print("OK")
