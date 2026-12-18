"""Thresholds and document rules for the MA 35 pre-flight check.

Numbers live here so a yearly update does not require hunting through logic.
Each rule carries an official source. "confidence": "check" means the page is real
but the exact wording should be re-read before treating the rule as settled.
"""

FINANCIAL_MINIMUM_2026 = {
    "under_24": 722.58,
    "from_24": 1308.39,
    "unit": "EUR per month",
    "max_months_in_advance": 12,
    "source_url": "https://www.oesterreich.gv.at/de/themen/bildung_und_ausbildung/hochschulen/universitaet/1/1/Seite.160201",
    "valid_for_year": 2026,
}

DECISION_PERIOD = {
    "days": 90,
    "extra_days_if_documents_requested": 90,
    "source_url": "https://oead.at/de/nach-oesterreich/einreise-und-aufenthalt/aufenthaltsbewilligung-student-kein-mobilitaetsprogramm",
    "valid_for_year": 2026,
}

PASSPORT_PHOTO = {
    "width_mm": 35,
    "height_mm": 45,
    "source_url": "https://www.bmi.gv.at/passbildkriterien",
    "valid_for_year": 2026,
}

# Filing in time is certain in practice; the "about 3 months" recommendation and the
# exact wien.gv.at subsection are marked check so nobody treats the URL as a quote.
RENEWAL_TIMING = {
    "file_before_expiry": True,
    "recommend_months_before": 3,
    "warn_if_days_left_under": 30,
    "source_url": "https://www.wien.gv.at/zusammenleben/einwanderung",
    "confidence": "check",
    "valid_for_year": 2026,
}

_OEAD = DECISION_PERIOD["source_url"]
_WIEN_STAY = RENEWAL_TIMING["source_url"]
_WIEN_EU = "https://www.wien.gv.at/amtswege/anmeldebescheinigung-ewr-buerger-schweizer"
_WIEN_MELD = "https://www.wien.gv.at/amtswege/anmelden-wohnsitz"
_FUNDS = FINANCIAL_MINIMUM_2026["source_url"]
_PHOTO = PASSPORT_PHOTO["source_url"]

REQUIRED_DOCS = {
    "valid_for_year": 2026,
    "student_renewal": [
        {"doc_type": "passport", "why": "A valid passport must be in the renewal file.", "source_url": _OEAD},
        {"doc_type": "photo", "why": "MA 35 needs a biometric photo for the new card.", "source_url": _PHOTO},
        {"doc_type": "residence_permit", "why": "The current Aufenthaltsbewilligung card is part of a renewal.", "source_url": _WIEN_STAY},
        {"doc_type": "meldezettel", "why": "The Meldebestätigung shows the registered Vienna address.", "source_url": _WIEN_MELD},
        {"doc_type": "enrolment_confirmation", "why": "A current Studienbestätigung shows you are still enrolled.", "source_url": _OEAD},
        {
            "doc_type": "study_success",
            "why": "A renewal needs proof of study progress for the past academic year.",
            "source_url": _OEAD,
            "confidence": "check",
        },
        {"doc_type": "health_insurance", "why": "You need health insurance that covers treatment in Austria.", "source_url": _OEAD},
        {"doc_type": "financial_proof", "why": "Funds must meet the student minimum for the period you apply for.", "source_url": _FUNDS},
        {"doc_type": "rental_contract", "why": "A Mietvertrag (or equivalent) shows you have somewhere to live.", "source_url": _OEAD},
    ],
    "student_first": [
        {"doc_type": "passport", "why": "A valid passport must be in the first application.", "source_url": _OEAD},
        {"doc_type": "photo", "why": "MA 35 needs a biometric photo for the card.", "source_url": _PHOTO},
        {"doc_type": "meldezettel", "why": "The Meldebestätigung shows the registered Vienna address.", "source_url": _WIEN_MELD},
        {"doc_type": "enrolment_confirmation", "why": "The Studienbestätigung shows admission or enrolment.", "source_url": _OEAD},
        {"doc_type": "health_insurance", "why": "You need health insurance that covers treatment in Austria.", "source_url": _OEAD},
        {"doc_type": "financial_proof", "why": "Funds must meet the student minimum for the period you apply for.", "source_url": _FUNDS},
        {"doc_type": "rental_contract", "why": "A Mietvertrag (or equivalent) shows you have somewhere to live.", "source_url": _OEAD},
    ],
    "eu_registration": [
        {"doc_type": "passport", "why": "EU registration needs a passport or national identity card.", "source_url": _WIEN_EU},
        {"doc_type": "meldezettel", "why": "The Meldebestätigung shows you live in Vienna.", "source_url": _WIEN_EU},
        {"doc_type": "enrolment_confirmation", "why": "Students show a Studienbestätigung as the purpose of stay.", "source_url": _WIEN_EU},
        {"doc_type": "health_insurance", "why": "You need health insurance cover in Austria, such as an EHIC.", "source_url": _WIEN_EU},
        {
            "doc_type": "financial_proof",
            "why": "EU registration asks for a declaration of sufficient resources, not a full bank file.",
            "source_url": _WIEN_EU,
        },
    ],
}

# Freshness window is an operational rule (older letters are often bounced), not a
# figure quoted from one statute. A Meldebestätigung stays valid while the person
# lives at that address, so it is not in this list.
FRESHNESS = {
    "doc_types": ["enrolment_confirmation", "financial_proof"],
    "months": 3,
    "source_url": _WIEN_STAY,
    "confidence": "check",
    "valid_for_year": 2026,
}

# Warn only when the surplus is under 2%. A 5% cushion is still the advice in the
# detail, but 9,000 € on an 8,670.96 € minimum (about 3.8% above) must stay "ok".
FINANCIAL_WARN_BELOW_RATIO = 1.02
