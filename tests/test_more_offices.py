"""Letter Decoder beyond MA 35: Finanzamt, ÖGK, OBS (ORF-Beitrag), university. No network.

The four letters are fictional (MUSTER) PDFs in demo_people/.
"""

from pathlib import Path

import pytest
from pypdf import PdfReader

from agent.letter_decoder import decode_letter, format_for_telegram

ROOT = Path(__file__).resolve().parent.parent / "demo_people"
TODAY = "2026-12-18"


def _decode(rel, **kw):
    text = "".join(page.extract_text() or "" for page in PdfReader(ROOT / rel).pages)
    return decode_letter(text, today=TODAY, **kw)


@pytest.fixture(scope="module")
def tax():
    return _decode("2_Lukas_EU_student/letter_Finanzamt_Bescheid_Gutschrift.pdf")


@pytest.fixture(scope="module")
def oegk():
    return _decode("3_Priya_just_arrived/letter_OEGK_Mahnung.pdf")


@pytest.fixture(scope="module")
def orf():
    return _decode("3_Priya_just_arrived/letter_OBS_ORF_Beitrag.pdf")


@pytest.fixture(scope="module")
def uni():
    return _decode("1_Olena_nonEU_student/letter_Universitaet_Fortsetzung.pdf")


# --- Finanzamt: tax decision with a refund ---------------------------------

def test_tax_decision_uses_the_letters_own_one_month_period(tax):
    assert tax["authority"] == "Finanzamt"
    assert tax["letter_type"] == "decision"
    assert tax["appeal"]["right"] == "Beschwerde"
    assert "month" in tax["appeal"]["period"].lower()
    assert tax["appeal"]["source"] == "letter"


def test_tax_refund_is_found_and_said_plainly(tax):
    assert tax["refund"] == 412.0
    assert "412.00" in tax["plain_summary"] and "back" in tax["plain_summary"].lower()


def test_tax_reference_is_the_steuernummer(tax):
    assert tax["reference_number"] == "03 000/0002"


# --- ÖGK: payment reminder ----------------------------------------------------

def test_oegk_reminder(oegk):
    assert oegk["authority"] == "ÖGK"
    assert oegk["letter_type"] == "payment_demand"
    assert any(a["amount"] == 157.68 for a in oegk["amounts"])


def test_oegk_consequence_is_specific(oegk):
    plain = " ".join(c["plain"] for c in oegk["consequences"]).lower()
    assert "insurance" in plain and "end" in plain


def test_insurance_number_is_never_used_as_reference(oegk):
    assert oegk["reference_number"] is None or "010101" not in oegk["reference_number"]


# --- OBS: ORF-Beitrag ------------------------------------------------------------

def test_obs_is_recognised(orf):
    assert orf["authority"] == "OBS (ORF-Beitrag)"
    assert orf["letter_type"] == "payment_demand"
    assert orf["reference_number"] == "9 000 000 003"


def test_obs_deadline_and_amount(orf):
    deadline = orf["deadlines"][0]
    assert deadline["due_date"] == "2027-01-15" and deadline["days_left"] == 28
    assert "183.60" in orf["next_step"]


# --- University: continuation fee ------------------------------------------------

def test_university_fee_is_a_payment_with_deadline(uni):
    assert uni["authority"] == "Universität Wien"
    assert uni["letter_type"] == "payment_demand"
    assert uni["deadlines"][0]["due_date"] == "2027-03-31"
    assert uni["reference_number"] == "12345678"


def test_university_consequence_and_permit_warning(uni):
    plain = " ".join(c["plain"] for c in uni["consequences"]).lower()
    assert "study" in plain and "closed" in plain
    assert any("residence permit" in flag.lower() for flag in uni["red_flags"])


# --- every new letter gives a concrete next step, no generic filler -----------------

@pytest.mark.parametrize("rel", [
    "2_Lukas_EU_student/letter_Finanzamt_Bescheid_Gutschrift.pdf",
    "3_Priya_just_arrived/letter_OEGK_Mahnung.pdf",
    "3_Priya_just_arrived/letter_OBS_ORF_Beitrag.pdf",
    "1_Olena_nonEU_student/letter_Universitaet_Fortsetzung.pdf",
])
def test_no_generic_filler(rel):
    result = _decode(rel)
    text = format_for_telegram(result)
    assert "the consequence it names applies" not in text
    assert "An Austrian authority wrote" not in text
    assert "note any date you must act on" not in text


# --- regression: the original demo letters still decode the same way ------------------

def test_ma35_letter_unchanged():
    result = _decode("1_Olena_nonEU_student/letter_MA35_Nachreichung.pdf")
    assert result["authority"] == "MA 35" and result["letter_type"] == "request_documents"
    assert result["reference_number"] == "MA35-9/2814467-2026"
    assert result["deadlines"][0]["due_date"] == "2026-12-22"


def test_parking_fine_unchanged():
    result = _decode("2_Lukas_EU_student/letter_Strafverfuegung_Parken.pdf")
    assert result["letter_type"] == "fine" and result["appeal"]["right"] == "Einspruch"
