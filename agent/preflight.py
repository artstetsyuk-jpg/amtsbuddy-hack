"""Deterministic MA 35 pre-flight check. No AI and no network.

Says whether the documents on file would likely be accepted today or sent back
for a Nachreichung. Every check points at a source in preflight_rules.
"""

import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

from agent.preflight_rules import (
    DECISION_PERIOD,
    FINANCIAL_MINIMUM_2026,
    FINANCIAL_WARN_BELOW_RATIO,
    FRESHNESS,
    PASSPORT_PHOTO,
    RENEWAL_TIMING,
    REQUIRED_DOCS,
)

DISCLAIMER = "Automatic pre-check, not legal advice. MA 35 decides. Sources linked per check."

# Name order and accents are ignored. Kovalenko/Kowalenko lands around 0.93, so
# 0.84 keeps that pair a warning and a clearly different name a failure.
NAME_WARN_RATIO = 0.84

_EMPTY_FIELDS = {
    "name_on_doc": None,
    "date_of_birth_on_doc": None,
    "valid_from": None,
    "valid_until": None,
    "address_on_doc": None,
    "issued_on": None,
    "amount_eur": None,
    "period_months": None,
    "language": None,
    "semester": None,
    "ects": None,
    "open_ended": None,
}

_FILENAME_TYPES = {
    "passport": "passport",
    "passport_photo": "photo",
    "photo": "photo",
    "residence_permit": "residence_permit",
    "meldezettel": "meldezettel",
    "meldezettel_form": "meldezettel",
    "enrolment_confirmation": "enrolment_confirmation",
    "study_success": "study_success",
    "health_insurance": "health_insurance",
    "financial_proof": "financial_proof",
    "rental_contract": "rental_contract",
}

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "run_preflight",
        "description": (
            "Check whether MA 35 would accept the current documents for a student "
            "residence permit (first issue or renewal) or an EU Anmeldebescheinigung, "
            "or would send them back. Uses the documents and profile already on file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "procedure": {
                    "type": "string",
                    "enum": ["student_renewal", "student_first", "eu_registration"],
                    "description": "Which MA 35 procedure to check.",
                },
                "submission_date": {
                    "type": "string",
                    "description": "Planned submission date, YYYY-MM-DD. Defaults to today in Vienna.",
                },
                "new_permit_until": {
                    "type": "string",
                    "description": "End of the permit being applied for, YYYY-MM-DD. Defaults to 12 months after submission.",
                },
            },
            "required": ["procedure"],
            "additionalProperties": False,
        },
    },
}


def _check(check_id, title, status, detail, fix, source_url, confidence="high"):
    return {
        "id": check_id,
        "title": title,
        "status": status,
        "detail": detail,
        "fix": fix,
        "source_url": source_url,
        "confidence": confidence,
    }


def parse_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def to_iso(value):
    found = parse_date(value)
    return found.isoformat() if found else None


def today_vienna():
    return datetime.now(ZoneInfo("Europe/Vienna")).date()


def add_months(day, months):
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    # calendar import kept local; month length only matters for the clamp
    import calendar
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def age_on(born, on_day):
    years = on_day.year - born.year
    if (on_day.month, on_day.day) < (born.month, born.day):
        years -= 1
    return years


def months_until(start, end, cap):
    """Calendar months from start to end, capped. Same day-of-month is exact (12, not 13)."""
    if end <= start:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    elif end.day > start.day:
        months += 1
    return min(cap, max(months, 1))


def _money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_eur(value):
    return f"{Decimal(value):,.2f}"


def _docs(documents, doc_type):
    return [doc for doc in documents or [] if doc.get("doc_type") == doc_type]


def _first(documents, doc_type):
    found = _docs(documents, doc_type)
    return found[0] if found else None


def _required_list(procedure):
    return list(REQUIRED_DOCS.get(procedure) or [])


def normalize_address(value):
    if not value:
        return ""
    text = str(value).lower().replace("ß", "ss")
    text = text.replace("str.", "strasse")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]", "", text)
    if text.endswith("wien"):
        text = text[:-4]
    return text


def _profile_address(profile):
    street = (profile.get("address_street") or "").strip()
    zip_code = str(profile.get("address_zip") or "").strip()
    if zip_code and zip_code not in street:
        return f"{street} {zip_code}".strip()
    return street


def _name_tokens(value):
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return tuple(sorted(re.findall(r"[a-z]+", text.lower())))


def _name_ratio(left, right):
    a = " ".join(_name_tokens(left))
    b = " ".join(_name_tokens(right))
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def check_required_docs(documents, procedure):
    needed = _required_list(procedure)
    present = {doc.get("doc_type") for doc in documents or []}
    missing = [item["doc_type"] for item in needed if item["doc_type"] not in present]
    source = needed[0]["source_url"] if needed else RENEWAL_TIMING["source_url"]
    if missing:
        first = next(item for item in needed if item["doc_type"] == missing[0])
        confidence = first.get("confidence") or "high"
        return _check(
            "required_docs",
            "Required documents",
            "missing",
            "Missing: " + ", ".join(missing) + ".",
            "Add the missing documents: " + ", ".join(missing) + ".",
            first["source_url"],
            confidence,
        )
    return _check(
        "required_docs",
        "Required documents",
        "ok",
        f"All {len(needed)} documents for {procedure} are in the set.",
        "No document is missing from the checklist.",
        source,
    )


def check_renewal_in_time(profile, procedure, submission):
    source = RENEWAL_TIMING["source_url"]
    confidence = RENEWAL_TIMING.get("confidence") or "high"
    if procedure != "student_renewal":
        return _check(
            "renewal_in_time",
            "Renewal filed in time",
            "ok",
            "Filing-before-expiry applies to residence-permit renewals, not to this procedure.",
            "No renewal deadline applies to this procedure.",
            source,
            confidence,
        )
    expiry = parse_date(profile.get("permit_valid_until"))
    if not expiry:
        return _check(
            "renewal_in_time",
            "Renewal filed in time",
            "warn",
            "The profile has no permit expiry, so the filing deadline cannot be checked.",
            "Add the current permit's expiry date (permit_valid_until).",
            source,
            confidence,
        )
    days_left = (expiry - submission).days
    recommend = RENEWAL_TIMING["recommend_months_before"]
    if submission > expiry:
        return _check(
            "renewal_in_time",
            "Renewal filed in time",
            "fail",
            (
                f"Permit already expired on {expiry.isoformat()} "
                f"({-days_left} days before submission on {submission.isoformat()}) "
                "– get advice immediately."
            ),
            "Get advice immediately: the permit already expired, so the stay may no longer be lawful.",
            source,
            confidence,
        )
    if days_left < RENEWAL_TIMING["warn_if_days_left_under"]:
        return _check(
            "renewal_in_time",
            "Renewal filed in time",
            "warn",
            (
                f"{days_left} days left (permit valid until {expiry.isoformat()}). "
                f"Still before expiry, but under 30 days. Filing about {recommend} months ahead is safer."
            ),
            "File the renewal now, before the permit expires.",
            source,
            confidence,
        )
    return _check(
        "renewal_in_time",
        "Renewal filed in time",
        "ok",
        (
            f"{days_left} days left (permit valid until {expiry.isoformat()}, "
            f"submission {submission.isoformat()}). In time. "
            f"MA 35 practice is to file about {recommend} months before expiry."
        ),
        "Keep the submission date before the permit expires.",
        source,
        confidence,
    )


def check_passport_validity(documents, submission, new_until):
    source = DECISION_PERIOD["source_url"]
    passport = _first(documents, "passport")
    if not passport:
        return _check(
            "passport_validity",
            "Passport covers the new permit",
            "missing",
            "No passport in the set.",
            "Add the passport, including the expiry date.",
            source,
            "check",
        )
    expiry = parse_date(passport.get("valid_until"))
    if not expiry:
        return _check(
            "passport_validity",
            "Passport covers the new permit",
            "warn",
            "The passport has no expiry date, so coverage of the new permit cannot be confirmed.",
            "Add the passport expiry date.",
            source,
            "check",
        )
    if expiry < submission:
        return _check(
            "passport_validity",
            "Passport covers the new permit",
            "fail",
            (
                f"Passport expired on {expiry.isoformat()}, before submission on {submission.isoformat()}."
            ),
            "Renew the passport before you submit.",
            source,
            "check",
        )
    if expiry < new_until:
        return _check(
            "passport_validity",
            "Passport covers the new permit",
            "warn",
            (
                f"Passport is valid on submission ({expiry.isoformat()}) but expires before "
                f"the new permit ends ({new_until.isoformat()}). Renew the passport first "
                "or the permit may be shortened."
            ),
            "Renew the passport first, or expect a permit that ends when the passport ends.",
            source,
            "check",
        )
    return _check(
        "passport_validity",
        "Passport covers the new permit",
        "ok",
        f"Passport valid until {expiry.isoformat()}, which covers the new permit until {new_until.isoformat()}.",
        "No passport renewal needed for this period.",
        source,
        "check",
    )


def _coverage_check(check_id, title, doc, submission, new_until, source, noun, expired_fix, gap_fix):
    if not doc:
        return _check(check_id, title, "missing", f"No {noun} in the set.", expired_fix, source, "check")
    if doc.get("open_ended") and not parse_date(doc.get("valid_until")):
        return _check(
            check_id,
            title,
            "ok",
            f"The {noun} has no end date (open-ended), so it covers the new permit.",
            f"Keep the {noun} in force for the whole permit.",
            source,
            "check",
        )
    expiry = parse_date(doc.get("valid_until"))
    if not expiry:
        # Rental contracts with a blank end date are treated as unlimited.
        if check_id == "rental_coverage":
            return _check(
                check_id,
                title,
                "ok",
                "Rental contract has no end date, treated as open-ended.",
                "If the lease is actually fixed-term, add the end date.",
                source,
                "check",
            )
        return _check(
            check_id,
            title,
            "warn",
            f"The {noun} has no end date, so coverage until {new_until.isoformat()} cannot be confirmed.",
            gap_fix,
            source,
            "check",
        )
    if expiry < submission:
        return _check(
            check_id,
            title,
            "fail",
            f"The {noun} ended on {expiry.isoformat()}, before submission on {submission.isoformat()}.",
            expired_fix,
            source,
            "check",
        )
    if expiry < new_until:
        gap_days = (new_until - expiry).days
        return _check(
            check_id,
            title,
            "warn",
            (
                f"The {noun} runs until {expiry.isoformat()}, the new permit until {new_until.isoformat()}, "
                f"a gap of {gap_days} days."
            ),
            gap_fix,
            source,
            "check",
        )
    return _check(
        check_id,
        title,
        "ok",
        f"The {noun} runs until {expiry.isoformat()}, which covers the new permit until {new_until.isoformat()}.",
        f"No extension of the {noun} is needed for this period.",
        source,
        "check",
    )


def check_insurance_coverage(documents, submission, new_until):
    return _coverage_check(
        "insurance_coverage",
        "Insurance covers the new permit",
        _first(documents, "health_insurance"),
        submission,
        new_until,
        DECISION_PERIOD["source_url"],
        "health insurance",
        "Get health insurance that is already valid on the submission date and lasts until the new permit ends.",
        "Extend the health insurance so it lasts until the new permit ends.",
    )


def check_rental_coverage(documents, procedure, submission, new_until):
    source = DECISION_PERIOD["source_url"]
    needs_rental = any(item["doc_type"] == "rental_contract" for item in _required_list(procedure))
    if not needs_rental:
        return _check(
            "rental_coverage",
            "Rental contract covers the new permit",
            "ok",
            "A rental contract is not required for this procedure.",
            "No rental contract is needed for this procedure.",
            "https://www.wien.gv.at/amtswege/anmeldebescheinigung-ewr-buerger-schweizer",
        )
    return _coverage_check(
        "rental_coverage",
        "Rental contract covers the new permit",
        _first(documents, "rental_contract"),
        submission,
        new_until,
        source,
        "rental contract",
        "Add a rental contract that is valid on the submission date.",
        "Extend the lease, or add a follow-up contract, so housing covers the new permit.",
    )


def check_address_consistency(profile, documents, procedure):
    source = RENEWAL_TIMING["source_url"]
    melde = _first(documents, "meldezettel")
    rental = _first(documents, "rental_contract")
    needs_rental = any(item["doc_type"] == "rental_contract" for item in _required_list(procedure))
    melde_addr = (melde or {}).get("address_on_doc") or ""
    rental_addr = (rental or {}).get("address_on_doc") or ""
    profile_addr = _profile_address(profile)
    norm_melde = normalize_address(melde_addr)
    norm_rental = normalize_address(rental_addr)
    norm_profile = normalize_address(profile_addr)
    if norm_melde and norm_rental and norm_melde != norm_rental:
        return _check(
            "address_consistency",
            "Address matches",
            "fail",
            (
                f"Meldezettel ({melde_addr}) and rental contract ({rental_addr}) differ. "
                "MA 35 needs proof you live where you are registered."
            ),
            "Use a rental contract for the same address as the Meldezettel, or update the registration.",
            source,
            "check",
        )
    if norm_melde and norm_profile and norm_melde != norm_profile and (not norm_rental or norm_melde == norm_rental):
        return _check(
            "address_consistency",
            "Address matches",
            "warn",
            f"Meldezettel ({melde_addr}) does not match the profile address ({profile_addr}).",
            "Update the profile address so it matches the Meldezettel.",
            source,
            "check",
        )
    if not needs_rental and not norm_rental:
        detail = "Rental contract is not part of this procedure."
        if norm_melde and norm_profile and norm_melde == norm_profile:
            detail = "Meldezettel matches the profile. No rental contract is required for this procedure."
        return _check(
            "address_consistency",
            "Address matches",
            "ok",
            detail,
            "No address change needed for this procedure.",
            source,
            "check",
        )
    if norm_melde and norm_rental:
        return _check(
            "address_consistency",
            "Address matches",
            "ok",
            f"Meldezettel and rental contract show the same address ({melde_addr}).",
            "No address change needed.",
            source,
            "check",
        )
    return _check(
        "address_consistency",
        "Address matches",
        "ok",
        "Not enough address lines to compare yet.",
        "Add the address on the Meldezettel and, where required, the rental contract.",
        source,
        "check",
    )


def check_identity_consistency(profile, documents):
    source = RENEWAL_TIMING["source_url"]
    names = []
    if profile.get("name"):
        names.append(("profile", profile["name"]))
    dobs = []
    profile_dob = parse_date(profile.get("date_of_birth"))
    if profile.get("date_of_birth"):
        dobs.append(("profile", profile.get("date_of_birth"), profile_dob))
    for doc in documents or []:
        if doc.get("name_on_doc"):
            names.append((doc.get("doc_type") or "document", doc["name_on_doc"]))
        if doc.get("date_of_birth_on_doc"):
            raw = doc["date_of_birth_on_doc"]
            dobs.append((doc.get("doc_type") or "document", raw, parse_date(raw)))
    parsed = [(label, raw, found) for label, raw, found in dobs if found]
    unique_dobs = {found for _, _, found in parsed}
    if len(unique_dobs) > 1:
        shown = ", ".join(f"{label} {raw}" for label, raw, _ in parsed)
        return _check(
            "identity_consistency",
            "Name and date of birth match",
            "fail",
            f"Date of birth differs: {shown}.",
            "Use the same date of birth on every document and in the profile.",
            source,
        )
    unparsed = [f"{label} {raw}" for label, raw, found in dobs if raw and not found]
    if unparsed:
        return _check(
            "identity_consistency",
            "Name and date of birth match",
            "warn",
            "Could not read a date of birth: " + ", ".join(unparsed) + ".",
            "Write dates as YYYY-MM-DD.",
            source,
        )
    if len(names) < 2:
        return _check(
            "identity_consistency",
            "Name and date of birth match",
            "ok",
            "Not enough names to compare.",
            "Add the name on each document.",
            source,
        )
    anchor_label, anchor = names[0]
    worst = 1.0
    worst_pair = None
    for label, name in names[1:]:
        ratio = _name_ratio(anchor, name)
        if ratio < worst:
            worst = ratio
            worst_pair = (label, name, ratio)
    if worst_pair and worst < 1.0:
        label, name, ratio = worst_pair
        if ratio >= NAME_WARN_RATIO:
            return _check(
                "identity_consistency",
                "Name and date of birth match",
                "warn",
                (
                    f"Possible transliteration: {label} has '{name}', profile/reference is "
                    f"'{anchor}' (similarity {ratio:.2f})."
                ),
                "Check the spelling against the passport. If it is the same person, keep one Latin spelling.",
                source,
            )
        return _check(
            "identity_consistency",
            "Name and date of birth match",
            "fail",
            f"Name mismatch: {label} has '{name}', which does not match '{anchor}'.",
            "Put the passport name on every document and in the profile.",
            source,
        )
    return _check(
        "identity_consistency",
        "Name and date of birth match",
        "ok",
        "Name and date of birth match across the profile and the documents that state them.",
        "No name change needed.",
        source,
    )


def check_financial_minimum(profile, documents, procedure, submission, new_until):
    source = FINANCIAL_MINIMUM_2026["source_url"]
    proof = _first(documents, "financial_proof")
    if procedure == "eu_registration":
        eu_source = source
        for item in _required_list("eu_registration"):
            if item["doc_type"] == "financial_proof":
                eu_source = item["source_url"]
        if not proof:
            return _check(
                "financial_minimum",
                "Funds meet the 2026 minimum",
                "missing",
                "No declaration of sufficient means in the set.",
                "Add the declaration of sufficient resources for the Anmeldebescheinigung.",
                eu_source,
            )
        amount = proof.get("amount_eur")
        detail = "A declaration of sufficient means is enough for the Anmeldebescheinigung."
        if amount is not None and amount != "":
            detail += f" The document shows {_fmt_eur(_money(amount))} €, noted only as information."
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "ok",
            detail,
            "No bank-balance check applies. The declaration is enough.",
            eu_source,
        )
    if not proof:
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "missing",
            "No financial proof in the set.",
            "Add a bank balance that covers the student minimum.",
            source,
        )
    born = parse_date(profile.get("date_of_birth"))
    if not born:
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "warn",
            "Date of birth is missing, so the under-24 rate cannot be chosen.",
            "Add date_of_birth to the profile.",
            source,
        )
    age = age_on(born, submission)
    rate = _money(FINANCIAL_MINIMUM_2026["under_24"] if age < 24 else FINANCIAL_MINIMUM_2026["from_24"])
    band = "under 24" if age < 24 else "24 or older"
    cap = FINANCIAL_MINIMUM_2026["max_months_in_advance"]
    months = months_until(submission, new_until, cap)
    required = _money(rate * months)
    formula = f"{rate:.2f} € × {months} = {_fmt_eur(required)} €"
    amount = proof.get("amount_eur")
    if amount is None or amount == "":
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "warn",
            f"No amount on the financial proof. 2026 {band} rate: {formula}.",
            "Add the available balance in EUR.",
            source,
        )
    have = _money(amount)
    note = f"2026 rate, age {age} ({band}): {formula}."
    if have < required:
        shortfall = _money(required - have)
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "fail",
            f"{note} The proof shows {_fmt_eur(have)} €, short by {shortfall:.2f} €.",
            f"Add {shortfall:.2f} € so the balance covers {formula}.",
            source,
        )
    cushion = _money(required * Decimal(str(FINANCIAL_WARN_BELOW_RATIO)))
    if have < cushion:
        return _check(
            "financial_minimum",
            "Funds meet the 2026 minimum",
            "warn",
            (
                f"{note} The proof shows {_fmt_eur(have)} €, under a 2% cushion. "
                "A 5% cushion is safer."
            ),
            "Keep a little more than the minimum in the account (about 5% if you can).",
            source,
        )
    return _check(
        "financial_minimum",
        "Funds meet the 2026 minimum",
        "ok",
        f"{note} The proof shows {_fmt_eur(have)} €, which meets the minimum.",
        "No extra funds are required for this period.",
        source,
    )


def check_study_success(documents, procedure):
    source = DECISION_PERIOD["source_url"]
    # Status stays ok when the document is present so a complete valid renewal can be
    # green. confidence "check" carries the caution: we do not invent an ECTS bar.
    sentence = (
        "MA 35 requires proof of study success for the past academic year – "
        "check your university's Studienerfolgsnachweis"
    )
    if procedure != "student_renewal":
        return _check(
            "study_success",
            "Study success",
            "ok",
            "Proof of study success is not required for this procedure.",
            "No Studienerfolgsnachweis is needed for this procedure.",
            source,
            "check",
        )
    doc = _first(documents, "study_success")
    if not doc:
        return _check(
            "study_success",
            "Study success",
            "missing",
            sentence + ". The document is not in the set.",
            "Add the university Studienerfolgsnachweis for the past academic year.",
            source,
            "check",
        )
    ects = doc.get("ects")
    detail = sentence + "."
    if ects is not None and ects != "":
        detail += f" This document shows {ects} ECTS."
    return _check(
        "study_success",
        "Study success",
        "ok",
        detail,
        "Confirm with the university that this Studienerfolgsnachweis is the form MA 35 wants.",
        source,
        "check",
    )


def check_document_freshness(documents, submission):
    source = FRESHNESS["source_url"]
    confidence = FRESHNESS["confidence"]
    cutoff = add_months(submission, -FRESHNESS["months"])
    notes = []
    stale = False
    seen = False
    for doc_type in FRESHNESS["doc_types"]:
        doc = _first(documents, doc_type)
        if not doc:
            continue
        seen = True
        issued = parse_date(doc.get("issued_on"))
        if not issued:
            stale = True
            notes.append(f"{doc_type} has no issue date")
        elif issued < cutoff:
            stale = True
            notes.append(f"{doc_type} issued {issued.isoformat()} (before {cutoff.isoformat()})")
        else:
            notes.append(f"{doc_type} issued {issued.isoformat()}")
    if not seen:
        return _check(
            "document_freshness",
            "Recent confirmations",
            "ok",
            "No enrolment confirmation or financial proof to date-check.",
            "Add those documents when you have them; they should be under 3 months old.",
            source,
            confidence,
        )
    if stale:
        return _check(
            "document_freshness",
            "Recent confirmations",
            "warn",
            "Older confirmations are often rejected – get a fresh one. " + "; ".join(notes) + ".",
            "Get a new Studienbestätigung and bank proof issued within the last 3 months.",
            source,
            confidence,
        )
    return _check(
        "document_freshness",
        "Recent confirmations",
        "ok",
        f"Issued on or after {cutoff.isoformat()} (within 3 months of {submission.isoformat()}): "
        + "; ".join(notes) + ".",
        "No fresher copies are needed.",
        source,
        confidence,
    )


def check_language(documents):
    source = "https://www.oesterreich.gv.at/themen/leben_in_oesterreich/aufenthalt.html"
    foreign = []
    for doc in documents or []:
        language = (doc.get("language") or "").strip().lower()
        if language == "other":
            foreign.append(doc.get("doc_type") or "document")
    if foreign:
        names = ", ".join(foreign)
        return _check(
            "language",
            "Language",
            "warn",
            f"{names} is not German or English and needs a certified German translation (gerichtlich beeidete Übersetzung).",
            f"Get a certified German translation (gerichtlich beeidete Übersetzung) for {names}.",
            source,
            "check",
        )
    return _check(
        "language",
        "Language",
        "ok",
        "No document is marked as a language other than German or English.",
        "No translation is needed for the documents that state a language.",
        source,
        "check",
    )


def check_photo(documents, procedure):
    source = PASSPORT_PHOTO["source_url"]
    width = PASSPORT_PHOTO["width_mm"]
    height = PASSPORT_PHOTO["height_mm"]
    if procedure == "eu_registration":
        return _check(
            "photo",
            "Passport photo",
            "ok",
            "A passport photo is not required for the Anmeldebescheinigung.",
            "No photo is needed for this procedure.",
            source,
        )
    if not _first(documents, "photo"):
        return _check(
            "photo",
            "Passport photo",
            "missing",
            f"No photo in the set. MA 35 expects {width}×{height} mm.",
            f"Add a biometric photo, {width}×{height} mm.",
            source,
        )
    return _check(
        "photo",
        "Passport photo",
        "ok",
        f"Photo is in the set. MA 35 expects {width}×{height} mm.",
        f"Check the print is {width}×{height} mm before you submit.",
        source,
    )


def run_preflight(profile, documents, procedure, submission_date=None, new_permit_until=None):
    profile = profile or {}
    documents = list(documents or [])
    submission = parse_date(submission_date) or today_vienna()
    new_until = parse_date(new_permit_until) or add_months(submission, 12)
    checks = [
        check_required_docs(documents, procedure),
        check_renewal_in_time(profile, procedure, submission),
        check_passport_validity(documents, submission, new_until),
        check_insurance_coverage(documents, submission, new_until),
        check_rental_coverage(documents, procedure, submission, new_until),
        check_address_consistency(profile, documents, procedure),
        check_identity_consistency(profile, documents),
        check_financial_minimum(profile, documents, procedure, submission, new_until),
        check_study_success(documents, procedure),
        check_document_freshness(documents, submission),
        check_language(documents),
        check_photo(documents, procedure),
    ]
    failures = sum(1 for item in checks if item["status"] in ("fail", "missing"))
    warnings = [item for item in checks if item["status"] == "warn"]
    blocking = [item for item in checks if item["status"] in ("fail", "missing")]
    score = max(0, 100 - 25 * failures - 8 * len(warnings))
    if failures:
        status = "red"
    elif warnings:
        status = "yellow"
    else:
        status = "green"
    needed = _required_list(procedure)
    present = {doc.get("doc_type") for doc in documents}
    missing_documents = [item["doc_type"] for item in needed if item["doc_type"] not in present]
    if blocking:
        next_step = blocking[0]["fix"]
    elif warnings:
        next_step = warnings[0]["fix"]
    else:
        next_step = "You can prepare the submission."
    return {
        "status": status,
        "score": score,
        "checks": checks,
        "missing_documents": missing_documents,
        "blocking": blocking,
        "warnings": warnings,
        "next_step": next_step,
        "summary_text": _summary(status, checks, next_step),
        "disclaimer": DISCLAIMER,
        "procedure": procedure,
        "submission_date": submission.isoformat(),
        "new_permit_until": new_until.isoformat(),
    }


def _summary(status, checks, next_step):
    icon = {"green": "✅", "yellow": "🟡", "red": "🔴"}[status]
    label = {
        "green": "Ready to submit",
        "yellow": "Risky – fix recommended",
        "red": "Likely to be sent back",
    }[status]
    problems = [item for item in checks if item["status"] in ("fail", "missing", "warn")]
    lines = [f"{icon} Pre-flight {status.upper()}: {label}."]
    if problems:
        lines.append("Top issues:")
        for index, item in enumerate(problems[:3], start=1):
            lines.append(f"{index}. {item['title']}: {item['fix']}")
    else:
        lines.append("No problems found.")
    extra = ""
    if status == "red":
        extra = (
            f" A Nachreichung can add another {DECISION_PERIOD['extra_days_if_documents_requested']} days "
            f"to the {DECISION_PERIOD['days']}-day decision period."
        )
    lines.append("Next: " + next_step)
    lines.append("Automatic pre-check, not legal advice. MA 35 decides." + extra)
    text = "\n".join(lines)
    if len(text) > 900:
        text = text[:897] + "..."
    return text


def run_tool(args, profile, documents):
    args = args or {}
    return run_preflight(
        profile,
        documents,
        args.get("procedure") or "student_renewal",
        submission_date=args.get("submission_date"),
        new_permit_until=args.get("new_permit_until"),
    )


def _value_after(text, label):
    patterns = (
        label + r"[ \t]*:[ \t]*([^\n]+)",
        label + r"[ \t]*\n[ \t]*([^\n]+)",
        label + r"[ \t]{2,}([^\n]+)",
        label + r"[ \t]+([^\n]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def _date_after(text, label):
    raw = _value_after(text, label)
    if raw:
        match = re.search(r"\d{2}\.\d{2}\.\d{4}", raw)
        if match:
            return to_iso(match.group(0))
    match = re.search(label + r"\s*(\d{2}\.\d{2}\.\d{4})", text, flags=re.IGNORECASE)
    if match:
        return to_iso(match.group(1))
    return None


def _parse_eur_token(token):
    token = token.strip()
    if "," in token:
        token = token.replace(".", "").replace(",", ".")
    return float(Decimal(token).quantize(Decimal("0.01")))


def extract_document_fields(pdf_path):
    """Best-effort fields from demo-PDF labels. Missing fields stay None."""
    fields = dict(_EMPTY_FIELDS)
    if Path(pdf_path).suffix.lower() != ".pdf":
        return fields
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(pdf_path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return fields
    if not text.strip():
        return fields

    family = _value_after(text, r"(?:^|\n)\s*Familienname")
    given = _value_after(text, r"(?:^|\n)\s*Vorname")
    surname = _value_after(text, r"(?:^|\n)\s*Surname")
    given_names = _value_after(text, r"(?:^|\n)\s*Given names")
    if family and given:
        fields["name_on_doc"] = f"{given} {family}"
    elif surname and given_names:
        fields["name_on_doc"] = f"{given_names} {surname}"
    else:
        holder = _value_after(text, r"Kontoinhaber/in") or _value_after(text, r"Versicherte Person")
        labeled = _value_after(text, r"(?:^|\n)\s*Name\b")
        if holder:
            fields["name_on_doc"] = holder.split("·")[0].strip()
        elif labeled:
            fields["name_on_doc"] = labeled.split("·")[0].strip().strip(",")
        else:
            match = re.search(
                r"(?:Frau|Herrn|Herr)\s+([A-ZÄÖÜ][\wÄÖÜäöüß\-]+(?:\s+[A-ZÄÖÜ][\wÄÖÜäöüß\-]+)+),\s+geboren",
                text,
            )
            if match:
                fields["name_on_doc"] = match.group(1).strip()

    fields["date_of_birth_on_doc"] = (
        _date_after(text, r"Date of birth")
        or _date_after(text, r"Geburtsdatum")
        or _date_after(text, r"geboren am")
    )
    fields["valid_until"] = _date_after(text, r"Date of expiry") or _date_after(text, r"Gültig bis")
    if fields["valid_until"] is None and re.search(r"\bunbefristet\b", text, flags=re.IGNORECASE):
        fields["open_ended"] = True
    fields["valid_from"] = (
        _date_after(text, r"Gültig ab")
        or _date_after(text, r"Mietbeginn")
        or _date_after(text, r"(?:^|\n)\s*Beginn")
    )
    issued = re.search(r"\b(?:Wien|Köln),\s*(\d{2}\.\d{2}\.\d{4})", text)
    if issued:
        fields["issued_on"] = to_iso(issued.group(1))
    else:
        fields["issued_on"] = _date_after(text, r"Date of issue")

    address = (
        _value_after(text, r"Unterkunft")
        or _value_after(text, r"Mietgegenstand\s+Wohnung")
        or _value_after(text, r"Wohnsitz bei Ausstellung:")
    )
    if not address:
        street = _value_after(text, r"(?:^|\n)\s*Straße")
        number = _value_after(text, r"Haus-Nr\.\s*/\s*Stiege\s*/\s*Tür")
        place = _value_after(text, r"PLZ\s*/\s*Ort")
        if street and place:
            address = " ".join(part for part in (street, number, place) if part)
    if address:
        fields["address_on_doc"] = address.strip()

    balance = re.search(r"Endsaldo[^\n]*?(\d{1,3}(?:\.\d{3})*,\d{2})", text)
    if balance:
        fields["amount_eur"] = _parse_eur_token(balance.group(1))

    ects_line = re.search(r"Summe ECTS[^\n]*", text)
    if ects_line:
        numbers = re.findall(r"\d+", ects_line.group(0))
        if numbers:
            fields["ects"] = int(numbers[-1])
    semester = re.search(r"((?:Winter|Sommer)semester\s+\d{4}/\d{2})", text)
    if semester:
        fields["semester"] = semester.group(1)
    return fields


def profile_from_json(raw):
    raw = raw or {}
    first = raw.get("first_name") or ""
    last = raw.get("last_name") or ""
    name = raw.get("name") or f"{first} {last}".strip()
    return {
        "name": name,
        "date_of_birth": to_iso(raw.get("date_of_birth")) or "",
        "nationality": raw.get("nationality") or "",
        "citizenship": raw.get("citizenship") or "",
        "address_street": raw.get("address_street") or "",
        "address_zip": str(raw.get("address_zip") or ""),
        "permit_valid_until": to_iso(raw.get("permit_valid_until")) or "",
        "university": raw.get("university") or "",
    }


def choose_procedure(profile, folder):
    citizenship = (profile.get("citizenship") or "").strip().lower().replace("-", "_")
    if citizenship == "eu":
        return "eu_registration"
    if citizenship in ("non_eu", "noneu"):
        return "student_renewal"
    if re.search(r"(^|[^a-z])eu([^a-z]|$)", str(folder).lower()):
        return "eu_registration"
    return "student_renewal"


def load_demo_person(folder, include_send_during_demo=True):
    folder = Path(folder)
    raw = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
    profile = profile_from_json(raw)
    documents = []
    dir_names = ["already_in_vault"]
    if include_send_during_demo:
        dir_names.append("send_during_demo")
    for dir_name in dir_names:
        directory = folder / dir_name
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            doc_type = _FILENAME_TYPES.get(path.stem.lower())
            if not doc_type:
                continue
            if path.suffix.lower() == ".pdf":
                fields = extract_document_fields(path)
            elif doc_type == "photo":
                fields = dict(_EMPTY_FIELDS)
            else:
                continue
            fields["doc_type"] = doc_type
            fields["file"] = str(path)
            documents.append(fields)
    return profile, documents


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Usage: python -m agent.preflight <folder> [submission_date]", file=sys.stderr)
        return 2
    profile, documents = load_demo_person(argv[0])
    procedure = choose_procedure(profile, argv[0])
    submission = argv[1] if len(argv) > 1 else None
    result = run_preflight(profile, documents, procedure, submission_date=submission)
    print(result["summary_text"])
    print(f"status: {result['status']}  score: {result['score']}  procedure: {procedure}")
    for item in result["checks"]:
        print(f"- {item['status']:7} {item['id']}: {item['detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
