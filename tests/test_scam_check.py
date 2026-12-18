"""Tests for agent/scam_check.py (spec: docs/scam_check_spec.md). No network."""

from pathlib import Path

import pytest
from pypdf import PdfReader

from agent import scam_check as sc

ROOT = Path(__file__).resolve().parent.parent / "demo_people"


def _text(rel):
    return "".join(p.extract_text() or "" for p in PdfReader(ROOT / rel).pages)


def _ids(result):
    return {s["id"] for s in result["signals"]}


def test_demo_scam_letter_is_likely_scam():
    result = sc.check_authenticity(_text("2_Lukas_EU_student/letter_SCAM_FinanzOnline_Rueckerstattung.pdf"))
    assert result["verdict"] == "likely_scam"
    assert result["claimed_authority"] == "Finanzamt"
    assert {"credentials_request", "unusual_payment", "foreign_iban", "unofficial_link",
            "refund_bait", "pressure", "lookalike_name", "generic_greeting", "no_reference"} <= _ids(result)
    assert result["summary_text"].startswith("🚨 This looks like a scam")
    assert result["advice"][0].startswith("Do not pay")


@pytest.mark.parametrize("rel", [
    "1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf",
    "2_Lukas_EU_student/letter_Strafverfuegung_Parken.pdf",
    "2_Lukas_EU_student/letter_Finanzamt_Bescheid_Gutschrift.pdf",
    "3_Priya_just_arrived/letter_OEGK_Mahnung.pdf",
    "3_Priya_just_arrived/letter_OBS_ORF_Beitrag.pdf",
    "1_Olena_nonEU_student/letter_Universitaet_Fortsetzung.pdf",
])
def test_real_demo_letters_look_genuine(rel):
    result = sc.check_authenticity(_text(rel))
    assert result["verdict"] == "looks_genuine", (rel, result["signals"])


def test_police_threat_with_paysafecard():
    text = ("Landespolizeidirektion Wien. Gegen Sie liegt ein Haftbefehl vor. Zahlen Sie sofort EUR 300 "
            "mit Paysafecard, sonst erfolgt die Verhaftung.")
    result = sc.check_authenticity(text)
    assert result["verdict"] == "likely_scam"
    assert {"unusual_payment", "pressure"} <= _ids(result)


def test_ma35_scam_email_gets_phone_number():
    text = ("MA 35 Einwanderung. Ihr Aufenthaltstitel wird gesperrt. Bestätigen Sie Ihre Daten innerhalb von "
            "24 Stunden unter https://ma35-termin-service.net und geben Sie Ihr Passwort ein.")
    result = sc.check_authenticity(text)
    assert result["verdict"] == "likely_scam" and result["claimed_authority"] == "MA 35"
    assert "+43 1 4000-3535" in result["advice"][1]


def test_official_links_are_fine():
    text = ("Magistrat der Stadt Wien, MA 35. GZ MA35-9/2814467-2026. Termin buchen: "
            "https://www.wien.gv.at/amtshelfer – Kontakt: post@ma35.wien.gv.at")
    result = sc.check_authenticity(text)
    assert result["verdict"] == "looks_genuine" and "unofficial_link" not in _ids(result)


def test_austrian_iban_is_fine_foreign_is_not():
    base = "Finanzamt Österreich, Steuernummer 03 000/0002. Bitte überweisen Sie auf IBAN "
    assert "foreign_iban" not in _ids(sc.check_authenticity(base + "AT61 1904 3002 3457 3201."))
    assert "foreign_iban" in _ids(sc.check_authenticity(base + "LT12 1000 0111 0100 1000."))


def test_suspicious_middle_band():
    text = "Sehr geehrter Kunde, Ihre ÖGK-Karte läuft ab. Bitte melden Sie sich sofort."
    result = sc.check_authenticity(text)
    assert result["verdict"] == "suspicious"
    assert result["summary_text"].startswith("This letter has some warning signs")


def test_no_authority_no_domain_signals():
    result = sc.check_authenticity("Hallo, schau dir https://example.com an.")
    assert result["claimed_authority"] is None
    assert "unofficial_link" not in _ids(result) and "no_reference" not in _ids(result)


def test_tool():
    assert sc.TOOL_SCHEMA["function"]["name"] == "check_authenticity"
    assert sc.run_tool({"text": "Sehr geehrter Kunde, zahlen Sie mit Bitcoin."})["verdict"] in ("suspicious", "likely_scam")
