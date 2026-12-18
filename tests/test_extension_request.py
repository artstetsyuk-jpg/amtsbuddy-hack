"""Tests for agent/extension_request.py (spec: docs/extension_request_spec.md). No network."""

from agent import extension_request as er

TODAY = "2026-12-18"
PROFILE = {"first_name": "Olena", "last_name": "Kovalenko", "date_of_birth": "14.03.2004"}
LETTER = {
    "authority": "MA 35",
    "reference_number": "MA35-9/2814467-2026",
    "letter_date": "2026-12-04",
    "deadline": "2026-12-22",
    "letter_type": "request_documents",
}
REASON = "Meine Eltern haben die Überweisung veranlasst; der aktualisierte Kontoauszug wird erst am 05.01.2027 ausgestellt."


def _draft(**kw):
    args = dict(profile=PROFILE, letter=LETTER, sending_now=["study_success", "enrolment_confirmation"],
                still_missing=["financial_proof"], reason=REASON, today=TODAY)
    args.update(kw)
    return er.draft_extension_request(**args)


def test_authority_deadline_can_be_extended():
    result = er.assess_extension("request_documents", "2026-12-22", TODAY)
    assert result["possible"] is True and result["kind"] == "authority"
    assert result["source_url"].startswith("https://")


def test_appeal_periods_cannot_be_extended():
    for letter_type in ("fine", "decision", "rejection"):
        result = er.assess_extension(letter_type, "2026-12-30", TODAY)
        assert result["possible"] is False and result["kind"] == "statutory"
        assert "law" in result["explanation"].lower()


def test_passed_deadline_is_not_possible():
    result = er.assess_extension("request_documents", "2026-12-10", TODAY)
    assert result["possible"] is False and result["kind"] == "passed"


def test_should_suggest():
    assert er.should_suggest_extension("2026-12-22", TODAY, "red", 0) is True
    assert er.should_suggest_extension("2026-12-22", TODAY, "green", 1) is True
    assert er.should_suggest_extension("2026-12-22", TODAY, "green", 0) is False
    assert er.should_suggest_extension("2027-02-01", TODAY, "red", 3) is False
    assert er.should_suggest_extension("2026-12-10", TODAY, "red", 3) is False


def test_ready_draft_has_exact_german_parts():
    result = _draft()
    assert result["status"] == "ready"
    assert result["subject"] == "GZ MA35-9/2814467-2026 – Ansuchen um Fristerstreckung – Olena Kovalenko, geb. 14.03.2004"
    body = result["body_de"]
    assert body.startswith("Sehr geehrte Damen und Herren,")
    assert "mit Ihrem Schreiben vom 04.12.2026 (GZ MA35-9/2814467-2026) wurde ich aufgefordert, bis 22.12.2026 Unterlagen nachzureichen." in body
    assert "Folgende Unterlagen übermittle ich Ihnen bereits heute: Studienerfolgsnachweis, Studienbestätigung." in body
    assert "um Erstreckung der Frist bis 05.01.2027: Nachweis ausreichender Unterhaltsmittel." in body
    assert "Begründung: " + REASON in body
    assert body.rstrip().endswith("Mit freundlichen Grüßen\nOlena Kovalenko")


def test_default_requested_until_rolls_to_working_day():
    # 2027-01-09 + 14 days... use a deadline whose +14 lands on a Sunday
    letter = dict(LETTER, deadline="2026-12-27")  # +14 = 2027-01-10 (Sunday) -> Monday 2027-01-11
    result = _draft(letter=letter)
    assert result["requested_until"] == "2027-01-11"


def test_requested_until_before_deadline_is_replaced_with_warning():
    result = _draft(requested_until="2026-12-20")
    assert result["requested_until"] == "2027-01-05"
    assert any("after the deadline" in w.lower() or "before the deadline" in w.lower() for w in result["warnings"])


def test_long_extension_gets_warning():
    result = _draft(requested_until="2027-03-01")
    assert result["requested_until"] == "2027-03-01"
    assert any("shorter" in w.lower() for w in result["warnings"])


def test_never_invents_a_reason():
    for reason in (None, "", "   ", "keine Zeit"):
        result = _draft(reason=reason)
        assert result["status"] == "needs_reason"
        assert result["body_de"] is None and result["question"]


def test_statutory_letter_refuses_and_points_to_advice():
    result = _draft(letter=dict(LETTER, letter_type="fine"))
    assert result["status"] == "not_possible" and result["body_de"] is None
    assert "Arbeiterkammer" in result["next_step"] or "ÖH" in result["next_step"]


def test_nothing_missing_is_not_possible():
    result = _draft(still_missing=[])
    assert result["status"] == "not_possible"


def test_warnings_always_say_deadline_keeps_running():
    result = _draft()
    text = " ".join(result["warnings"]).lower()
    assert "22.12.2026" in text and "does not stop the deadline" in text
    assert "no legal right" in text


def test_empty_sending_now_adds_warning_and_no_today_line():
    result = _draft(sending_now=[])
    assert "bereits heute" not in result["body_de"]
    assert any("already have" in w.lower() for w in result["warnings"])


def test_no_reference_and_no_letter_date_are_never_invented():
    letter = dict(LETTER, reference_number=None, letter_date=None)
    result = _draft(letter=letter)
    assert "GZ" not in result["subject"] and "GZ" not in result["body_de"]
    assert "mit Ihrem Schreiben wurde ich aufgefordert" in result["body_de"]


def test_hearing_request_wording():
    result = _draft(letter=dict(LETTER, letter_type="hearing_request"))
    assert "eine Stellungnahme abzugeben." in result["body_de"]


def test_summary_and_tool():
    result = _draft()
    assert "05.01.2027" in result["summary_en"] and "financial proof" in result["summary_en"]
    assert er.TOOL_SCHEMA["function"]["name"] == "draft_extension_request"
    via_tool = er.run_tool({"reason": REASON}, PROFILE, LETTER,
                           vault_doc_types=["study_success", "enrolment_confirmation", "passport"],
                           requested_types=["study_success", "enrolment_confirmation", "financial_proof"])
    assert via_tool["status"] == "ready"
    assert "Nachweis ausreichender Unterhaltsmittel" in via_tool["body_de"]
