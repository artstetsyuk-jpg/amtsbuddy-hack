"""Website upload of the demo scam PDF stops before save, draft or preflight. No network."""

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

import app
from agent import brain
from agent import config
from agent import storage

SCAM = (
    Path(__file__).resolve().parent.parent
    / "demo_people"
    / "2_Lukas_EU_student"
    / "letter_SCAM_FinanzOnline_Rueckerstattung.pdf"
)


def test_website_upload_of_scam_pdf_returns_scam_type(monkeypatch):
    folder = tempfile.TemporaryDirectory()
    root = Path(folder.name)
    vault = root / "vault"
    output = root / "output"
    vault.mkdir()
    output.mkdir()
    previous = (config.DATA_DIR, config.VAULT_DIR, config.OUTPUT_DIR)
    config.DATA_DIR = root
    config.VAULT_DIR = vault
    config.OUTPUT_DIR = output

    def no_llm(messages, tool_defs=None):
        raise AssertionError("scam upload must not call the model")

    monkeypatch.setattr(brain, "llm_call", no_llm)
    try:
        with TestClient(app.app) as client:
            with SCAM.open("rb") as handle:
                response = client.post(
                    "/api/upload",
                    files={"file": (SCAM.name, handle, "application/pdf")},
                )
        assert response.status_code == 200
        data = response.json()
        assert data["type"] == "suspected_scam"
        assert data["letter"] is False
        assert "scam" in (data.get("reply") or "").lower()
        assert storage.list_letters() == []
        assert storage.list_documents() == []
        assert list(vault.glob("*")) == []
        state = storage.get_state()
        assert state.get("last_draft") in (None, {})
        assert state.get("last_preflight") in (None, {})
        assert (state.get("last_scam_check") or {}).get("verdict") == "likely_scam"
    finally:
        config.DATA_DIR, config.VAULT_DIR, config.OUTPUT_DIR = previous
        folder.cleanup()
