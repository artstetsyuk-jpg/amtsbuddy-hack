"""MA 35 pre-flight rules. No network. Submission date is fixed at 2026-12-18."""

from agent.preflight import run_preflight

SUBMISSION = "2026-12-18"
NEW_PERMIT = "2027-12-18"


def _profile(**overrides):
    profile = {
        "name": "Olena Kovalenko",
        "date_of_birth": "2004-06-01",
        "nationality": "Ukraine",
        "citizenship": "non_eu",
        "address_street": "Seestadtstraße 27/3/12",
        "address_zip": "1220",
        "permit_valid_until": "2027-06-01",
        "university": "Universität Wien",
    }
    profile.update(overrides)
    return profile


def _doc(doc_type, **overrides):
    document = {
        "doc_type": doc_type,
        "name_on_doc": "Olena Kovalenko",
        "date_of_birth_on_doc": "2004-06-01",
        "valid_from": None,
        "valid_until": None,
        "address_on_doc": None,
        "issued_on": "2026-11-01",
        "amount_eur": None,
        "period_months": None,
        "language": "de",
        "semester": None,
        "ects": None,
        "file": None,
    }
    document.update(overrides)
    return document


def _complete_documents():
    address = "Seestadtstraße 27/3/12, 1220 Wien"
    return [
        _doc("passport", valid_until="2028-01-01"),
        _doc("photo", name_on_doc=None, date_of_birth_on_doc=None, language=None, issued_on=None),
        _doc("residence_permit", valid_until="2027-06-01"),
        _doc("meldezettel", address_on_doc=address),
        _doc("enrolment_confirmation", semester="Wintersemester 2026/27"),
        _doc("study_success", ects=42),
        _doc("health_insurance", valid_until="2028-01-01"),
        _doc("financial_proof", amount_eur=9500),
        _doc("rental_contract", address_on_doc=address),
    ]


def _run(documents=None, profile=None, procedure="student_renewal", new_permit_until=NEW_PERMIT):
    return run_preflight(
        profile if profile is not None else _profile(),
        _complete_documents() if documents is None else documents,
        procedure,
        submission_date=SUBMISSION,
        new_permit_until=new_permit_until,
    )


def _by_id(result, check_id):
    for item in result["checks"]:
        if item["id"] == check_id:
            return item
    raise AssertionError(check_id)


def test_complete_set_is_green():
    result = _run()
    assert result["status"] == "green"
    assert result["score"] == 100
    assert result["missing_documents"] == []
    assert result["blocking"] == []


def test_missing_study_success_is_red():
    documents = [doc for doc in _complete_documents() if doc["doc_type"] != "study_success"]
    result = _run(documents)
    assert result["status"] == "red"
    assert "study_success" in result["missing_documents"]


def test_insurance_gap_is_171_days():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "health_insurance":
            doc["valid_until"] = "2027-06-30"
    result = _run(documents)
    check = _by_id(result, "insurance_coverage")
    assert check["status"] == "warn"
    assert "171" in check["detail"]


def test_financial_minimum_amounts_and_age_band():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "financial_proof":
            doc["amount_eur"] = 8000
    low = _run(documents)
    low_check = _by_id(low, "financial_minimum")
    assert low_check["status"] == "fail"
    assert "670.96" in low_check["detail"]

    for doc in documents:
        if doc["doc_type"] == "financial_proof":
            doc["amount_eur"] = 9000
    enough = _run(documents)
    assert _by_id(enough, "financial_minimum")["status"] == "ok"

    older = _run(profile=_profile(date_of_birth="2001-01-01"))
    assert "1308.39" in _by_id(older, "financial_minimum")["detail"]


def test_address_normalization():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "meldezettel":
            doc["address_on_doc"] = "Seestadtstraße 27/3/12, 1220 Wien"
        if doc["doc_type"] == "rental_contract":
            doc["address_on_doc"] = "Seestadtstr. 27/3/12 1220 Wien"
    same = _run(documents)
    assert _by_id(same, "address_consistency")["status"] == "ok"

    for doc in documents:
        if doc["doc_type"] == "rental_contract":
            doc["address_on_doc"] = "Hauptstraße 1, 1220 Wien"
    different = _run(documents)
    assert _by_id(different, "address_consistency")["status"] == "fail"


def test_name_order_and_transliteration():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "passport":
            doc["name_on_doc"] = "KOVALENKO Olena"
    ordered = _run(documents)
    assert _by_id(ordered, "identity_consistency")["status"] == "ok"

    for doc in documents:
        if doc["doc_type"] == "passport":
            doc["name_on_doc"] = "Olena Kowalenko"
    variant = _run(documents)
    assert _by_id(variant, "identity_consistency")["status"] == "warn"


def test_passport_expiry_warns_or_fails():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "passport":
            doc["valid_until"] = "2027-06-01"
    shortened = _run(documents)
    assert _by_id(shortened, "passport_validity")["status"] == "warn"

    for doc in documents:
        if doc["doc_type"] == "passport":
            doc["valid_until"] = "2026-01-01"
    expired = _run(documents)
    assert _by_id(expired, "passport_validity")["status"] == "fail"


def test_renewal_after_expiry_fails():
    result = _run(profile=_profile(permit_valid_until="2026-12-01"))
    assert _by_id(result, "renewal_in_time")["status"] == "fail"


def test_other_language_warns():
    documents = _complete_documents()
    documents[0]["language"] = "other"
    result = _run(documents)
    assert _by_id(result, "language")["status"] == "warn"


def test_eu_declaration_ignores_low_balance():
    result = run_preflight(
        _profile(citizenship="eu", name="Lukas Schneider"),
        [_doc("financial_proof", amount_eur=6850, name_on_doc="Lukas Schneider")],
        "eu_registration",
        submission_date=SUBMISSION,
    )
    check = _by_id(result, "financial_minimum")
    assert check["id"] == "financial_minimum"
    assert check["status"] == "ok"


def test_meldezettel_does_not_age_out():
    documents = _complete_documents()
    for doc in documents:
        if doc["doc_type"] == "meldezettel":
            doc["issued_on"] = "2025-09-22"
    fresh = _run(documents)
    assert _by_id(fresh, "document_freshness")["status"] == "ok"

    for doc in documents:
        if doc["doc_type"] == "enrolment_confirmation":
            doc["issued_on"] = "2025-09-22"
    stale = _run(documents)
    enrolment = _by_id(stale, "document_freshness")
    assert enrolment["status"] == "warn"
    assert "older confirmations are often rejected – get a fresh one" in enrolment["detail"].lower()
