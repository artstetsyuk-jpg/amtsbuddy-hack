"""A real upload uses the pipeline when an API key is set. No network."""

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import config
import app


def _temp_data():
    folder = tempfile.TemporaryDirectory()
    previous = (config.DATA_DIR, config.XAI_API_KEY)
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR, config.XAI_API_KEY = previous
    folder.cleanup()


def test_keyed_upload_uses_the_pipeline_and_not_demo_data(monkeypatch):
    folder, previous = _temp_data()
    config.XAI_API_KEY = "present"
    calls = {"n": 0}

    def fake_upload(path, channel="web"):
        calls["n"] += 1
        return {"ok": True, "type": "bank", "reply": "Pre-flight is green."}

    monkeypatch.setattr("agent.pipeline.handle_upload", fake_upload)
    try:
        sample = Path(folder.name) / "financial_proof.pdf"
        sample.write_bytes(b"%PDF-1.1")
        result = app._ingest(sample, "financial_proof.pdf", ".pdf", demo=False)
        assert calls["n"] == 1
        assert result["type"] == "bank"
        assert "demo data" not in result["reply"]
        assert result["demo"] is False
    finally:
        _restore(folder, previous)


def test_keyed_upload_does_not_store_demo_data_when_the_pipeline_raises(monkeypatch):
    folder, previous = _temp_data()
    config.XAI_API_KEY = "present"

    def broken_upload(path, channel="web"):
        raise RuntimeError("gmail refused the draft")

    monkeypatch.setattr("agent.pipeline.handle_upload", broken_upload)
    try:
        sample = Path(folder.name) / "financial_proof.pdf"
        sample.write_bytes(b"%PDF-1.1")
        result = app._ingest(sample, "financial_proof.pdf", ".pdf", demo=False)
        assert result["ok"] is False
        assert result["demo"] is False
        assert result["type"] == ""
        assert result["reply"] == "Could not read this file. Try again."
        assert "letter reader is not available" not in result["reply"]
        assert "demo data" not in result["reply"]
    finally:
        _restore(folder, previous)

