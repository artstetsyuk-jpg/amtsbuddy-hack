"""Draft a Fristerstreckung (deadline extension). No AI, no network."""

from datetime import date, timedelta

from agent.letter_decoder import roll_to_working_day, vienna_today

SOURCE_URL = (
    "https://www.ris.bka.gv.at/NormDokument.wxe"
    "?Abfrage=Bundesnormen&Gesetzesnummer=10005768&Paragraf=33"
)

AUTHORITY_TYPES = {"request_documents", "hearing_request"}
STATUTORY_TYPES = {"fine", "decision", "rejection"}

DOC_DE = {
    "passport": "Reisepass (Kopie)",
    "residence_permit": "Aufenthaltstitel (Kopie)",
    "photo": "Lichtbild",
    "meldezettel": "Meldebestätigung",
    "rental_contract": "Mietvertrag",
    "enrolment_confirmation": "Studienbestätigung",
    "study_success": "Studienerfolgsnachweis",
    "financial_proof": "Nachweis ausreichender Unterhaltsmittel",
    "health_insurance": "Nachweis Krankenversicherung",
}

REASON_QUESTION = (
    "Why do you need more time? For example: the bank statement is only issued on 05.01. "
    "A concrete reason makes approval more likely."
)

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "draft_extension_request",
        "description": (
            "Prepare a German Fristerstreckung draft asking the authority for more time "
            "on a deadline the authority set. Does not send the email. "
            "Needs a concrete reason from the person."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Concrete reason from the person. Do not invent one.",
                },
                "requested_until": {
                    "type": "string",
                    "description": "Requested new deadline, YYYY-MM-DD. Optional.",
                },
                "letter_id": {
                    "type": "string",
                    "description": "Id of the authority letter this request refers to.",
                },
            },
            "required": ["reason"],
        },
    },
}


def _as_date(value):
    if isinstance(value, date):
        return value
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _dot(value):
    parsed = value if isinstance(value, date) else _as_date(value)
    if parsed is None:
        return ""
    return parsed.strftime("%d.%m.%Y")


def _text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _dob(value):
    text = _text(value) or ""
    if text and "-" in text:
        parsed = _as_date(text)
        if parsed is not None:
            return parsed.strftime("%d.%m.%Y")
    return text


def _full_name(profile):
    profile = profile or {}
    return " ".join(
        part for part in (_text(profile.get("first_name")), _text(profile.get("last_name"))) if part
    )


def _de_docs(doc_types):
    return ", ".join(DOC_DE.get(doc_type, "sonstige Unterlagen") for doc_type in doc_types)


def _en_docs(doc_types):
    return ", ".join(doc_type.replace("_", " ") for doc_type in doc_types)


def _authority_name(letter):
    return _text((letter or {}).get("authority")) or "the office"


def _empty(status, summary, next_step, question=None):
    return {
        "status": status,
        "subject": None,
        "body_de": None,
        "requested_until": None,
        "summary_en": summary,
        "question": question,
        "warnings": [],
        "next_step": next_step,
    }


def assess_extension(letter_type, deadline, today=None):
    """Whether this deadline can be extended under the AVG."""
    today_d = _as_date(today) if today else vienna_today()
    deadline_d = _as_date(deadline)
    if deadline_d is not None and today_d is not None and today_d > deadline_d:
        return {
            "possible": False,
            "kind": "passed",
            "explanation": (
                "This deadline has already passed, so it cannot be extended. "
                "Contact the office today and get advice."
            ),
            "source_url": SOURCE_URL,
        }
    if letter_type in AUTHORITY_TYPES:
        return {
            "possible": True,
            "kind": "authority",
            "explanation": (
                "This deadline was set by the authority, so you can ask for more time. "
                "There is no legal right to an extension, and the request does not stop the deadline."
            ),
            "source_url": SOURCE_URL,
        }
    if letter_type in STATUTORY_TYPES:
        return {
            "possible": False,
            "kind": "statutory",
            "explanation": (
                "Appeal periods are set by law and cannot be extended. "
                "Get advice from ÖH Beratung or the Arbeiterkammer."
            ),
            "source_url": SOURCE_URL,
        }
    return {
        "possible": False,
        "kind": "unknown",
        "explanation": "Check the letter or ask the office whether this deadline can be extended.",
        "source_url": SOURCE_URL,
    }


def should_suggest_extension(deadline, today, preflight_status, missing_count):
    """True when the deadline is within 7 days and documents are still a problem."""
    deadline_d = _as_date(deadline)
    today_d = _as_date(today) if today else vienna_today()
    if deadline_d is None or today_d is None:
        return False
    days_left = (deadline_d - today_d).days
    if days_left < 0 or days_left > 7:
        return False
    return preflight_status == "red" or (missing_count or 0) > 0


def _default_until(deadline_d):
    rolled, _reason = roll_to_working_day(deadline_d + timedelta(days=14))
    return rolled


def _choose_until(deadline_d, requested_until):
    """Return (date, warnings). A date that is not after the deadline is replaced."""
    default = _default_until(deadline_d)
    given = _as_date(requested_until) if requested_until else None
    if given is None:
        if _text(requested_until):
            return default, [
                "The requested date must be after the deadline; the default working day was used instead."
            ]
        return default, []
    if given <= deadline_d:
        return default, [
            "The requested date must be after the deadline; the default working day was used instead."
        ]
    warnings = []
    if (given - deadline_d).days > 30:
        warnings.append(
            "This extension is longer than 30 days; a shorter extension is more likely to be approved."
        )
    return given, warnings


def _opening(letter, deadline_d):
    letter_date = _text(letter.get("letter_date"))
    reference = _text(letter.get("reference_number"))
    schreiben = "mit Ihrem Schreiben"
    if letter_date and _as_date(letter_date):
        schreiben += f" vom {_dot(letter_date)}"
    if reference:
        schreiben += f" (GZ {reference})"
    if letter.get("letter_type") == "hearing_request":
        task = f"bis {_dot(deadline_d)} eine Stellungnahme abzugeben."
    else:
        task = f"bis {_dot(deadline_d)} Unterlagen nachzureichen."
    return f"{schreiben} wurde ich aufgefordert, {task}"


def _subject(profile, reference):
    who = f"{_full_name(profile)}, geb. {_dob((profile or {}).get('date_of_birth'))}"
    if reference:
        return f"GZ {reference} – Ansuchen um Fristerstreckung – {who}"
    return f"Ansuchen um Fristerstreckung – {who}"


def _body(profile, letter, sending_now, still_missing, reason, until_d, deadline_d):
    paragraphs = [
        "Sehr geehrte Damen und Herren,",
        _opening(letter, deadline_d),
    ]
    if sending_now:
        paragraphs.append(
            "Folgende Unterlagen übermittle ich Ihnen bereits heute: "
            f"{_de_docs(sending_now)}."
        )
    paragraphs.extend([
        "Für folgende Unterlagen ersuche ich höflich um Erstreckung der Frist "
        f"bis {_dot(until_d)}: {_de_docs(still_missing)}.",
        f"Begründung: {reason.strip()}",
        "Ich werde die fehlenden Unterlagen unverzüglich nach Erhalt übermitteln.",
        "Für Rückfragen stehe ich Ihnen gerne zur Verfügung.",
        "Mit freundlichen Grüßen\n" + _full_name(profile),
    ])
    return "\n\n".join(paragraphs)


def _next_step(kind):
    if kind == "statutory":
        return (
            "File the Einspruch/Beschwerde within the period stated in the letter, "
            "or get advice from ÖH Beratung or the Arbeiterkammer."
        )
    if kind == "passed":
        return "The deadline has passed – contact the office today and get advice."
    return "Check the letter or ask the office whether more time is possible."


def draft_extension_request(profile, letter, sending_now, still_missing, reason,
                            requested_until=None, today=None):
    """Build the German draft, or say why it cannot be prepared yet."""
    letter = letter or {}
    sending_now = list(sending_now or [])
    still_missing = list(still_missing or [])
    assessment = assess_extension(letter.get("letter_type") or "", letter.get("deadline"), today)
    if not assessment["possible"]:
        return _empty("not_possible", assessment["explanation"], _next_step(assessment["kind"]))
    if not still_missing:
        return _empty(
            "not_possible",
            "Nothing is missing. Send the documents instead.",
            "Send the documents you already have before the deadline.",
        )
    if len((reason or "").strip()) < 15:
        return _empty(
            "needs_reason",
            "A concrete reason is required before this request can be drafted.",
            "Reply with a concrete reason why you need more time.",
            question=REASON_QUESTION,
        )

    deadline_d = _as_date(letter.get("deadline"))
    until_d, extra_warnings = _choose_until(deadline_d, requested_until)
    authority = _authority_name(letter)
    deadline_dots = _dot(deadline_d)
    until_dots = _dot(until_d)
    reference = _text(letter.get("reference_number"))
    warnings = [
        (
            f"Send this before {deadline_dots}. The request does not stop the deadline – "
            f"if {authority} does not agree, it can decide after that date."
        ),
        "There is no legal right to an extension; the office decides.",
    ]
    if not sending_now:
        warnings.append(
            "Send every document you already have now – a request with nothing attached is weaker."
        )
    warnings.extend(extra_warnings)
    summary = (
        f"I prepared a request to {authority} to extend the deadline "
        f"from {deadline_dots} to {until_dots} for: {_en_docs(still_missing)}.\n"
        f"Review it and send it yourself before {deadline_dots}."
    )
    return {
        "status": "ready",
        "subject": _subject(profile, reference),
        "body_de": _body(profile, letter, sending_now, still_missing, reason, until_d, deadline_d),
        "requested_until": until_d.isoformat(),
        "summary_en": summary,
        "question": None,
        "warnings": warnings,
        "next_step": "Review the German draft and send it yourself before the deadline.",
    }


def run_tool(args, profile, letter, vault_doc_types, requested_types):
    """Map vault documents onto the draft. The caller saves it with draft_email."""
    args = args or {}
    vault = set(vault_doc_types or [])
    requested = list(requested_types or [])
    sending_now = [doc_type for doc_type in requested if doc_type in vault]
    still_missing = [doc_type for doc_type in requested if doc_type not in vault]
    return draft_extension_request(
        profile,
        letter,
        sending_now,
        still_missing,
        args.get("reason"),
        requested_until=args.get("requested_until"),
        today=args.get("today"),
    )
