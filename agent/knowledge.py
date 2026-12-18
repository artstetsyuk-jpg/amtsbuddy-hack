"""Vienna paperwork: steps, documents, offices, and the plan's automatic rules."""

import calendar
from datetime import date, datetime, timedelta
from urllib.parse import quote

from agent import config
from agent import storage

DOC_TYPES = {
    "passport": {"en": "Passport", "de": "Reisepass"},
    "residence_permit": {"en": "Residence permit", "de": "Aufenthaltstitel"},
    "meldezettel": {"en": "Registration confirmation", "de": "Meldebestätigung"},
    "meldezettel_form": {"en": "Registration form", "de": "Meldezettel"},
    "enrolment_confirmation": {"en": "Enrolment confirmation", "de": "Inskriptionsbestätigung"},
    "study_success": {"en": "Proof of study progress", "de": "Studienerfolgsnachweis"},
    "health_insurance": {"en": "Health insurance", "de": "Krankenversicherung"},
    "financial_proof": {"en": "Proof of sufficient funds", "de": "Finanzierungsnachweis"},
    "rental_contract": {"en": "Rental contract", "de": "Mietvertrag"},
    "photo": {"en": "Passport photo", "de": "Passfoto"},
    "other": {"en": "Other document", "de": "Sonstiges Dokument"},
}

# Districts are the Vienna Bezirk numbers that each EWR desk covers.
OFFICES = {
    "ma35_ewr_50": {
        "name": "MA 35 – EWR Referat 5.0",
        "address": "Arndtstraße 65-67, 1120 Wien",
        "districts": [3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 23],
        "opening_hours": "By appointment only.",
        "sources": ["https://www.wien.gv.at/kontakt/ma35-terminbuchung-eu-buerger"],
    },
    "ma35_ewr_51": {
        "name": "MA 35 – Referat 5.1",
        "address": "Karmelitergasse 9, 1020 Wien",
        "districts": [1, 2, 9, 15, 16, 17, 18, 19, 20, 21, 22],
        "opening_hours": "By appointment only.",
        "sources": ["https://www.wien.gv.at/amtswege/anmeldebescheinigung-ewr-buerger-schweizer"],
    },
    "ma35_third_country": {
        "name": "MA 35 – third-country nationals",
        "address": "Dresdner Straße 93, 1200 Wien",
        "opening_hours": "By appointment only.",
        "sources": ["https://www.wien.gv.at/zusammenleben/einwanderung"],
    },
    "oegk": {
        "name": "ÖGK Landesstelle Wien",
        "address": "Wienerbergstraße 15-19, 1100 Wien",
        "opening_hours": "See the ÖGK page for current counter hours.",
        "sources": ["https://www.gesundheitskasse.at/"],
    },
}

POLICE_STATIONS = [
    "Innere Stadt",
    "Landstraße",
    "Margareten",
    "Josefstadt",
    "Favoriten",
    "Simmering",
    "Meidling",
    "Fünfhaus",
    "Ottakring",
    "Döbling",
    "Brigittenau",
    "Floridsdorf",
    "Liesing",
]

BMI_BOOKING = (
    "https://citizen.bmi.gv.at/at.gv.bmi.fnsetvweb-p/etv/public/sva/Terminvereinbarung?locale=en"
)

STEPS = {
    "meldezettel": {
        "title": "Register your address (Meldezettel)",
        "why": "Everyone living in Vienna must register the new address within 3 days of moving in.",
        "applies": "everyone",
        "deadline_rule": "Within 3 days of moving in.",
        "documents": ["passport", "meldezettel_form", "rental_contract"],
        "done_when_doc": "meldezettel",
        "sources": [
            "https://www.wien.gv.at/amtswege/anmelden-wohnsitz",
            "https://www.oesterreich.gv.at/themen/dokumente_und_recht/an_abmeldung_des_wohnsitzes.html",
        ],
    },
    "health_insurance": {
        "title": "Health insurance",
        "why": "You need health cover to live here, to enrol, and for any residence step.",
        "applies": "everyone",
        "deadline_rule": "Get cover as soon as your address is registered.",
        "documents": ["passport", "meldezettel"],
        "done_when_doc": "health_insurance",
        "sources": [
            "https://www.gesundheitskasse.at/",
            "https://www.oesterreich.gv.at/themen/gesundheit.html",
        ],
    },
    "eu_registration": {
        "title": "Registration certificate (Anmeldebescheinigung)",
        "why": "EU, EEA and Swiss citizens who stay longer than 3 months must register within 4 months.",
        "applies": "eu",
        "deadline_rule": "Within 4 months of arrival.",
        "documents": [
            "passport",
            "meldezettel",
            "health_insurance",
            "enrolment_confirmation",
            "financial_proof",
        ],
        "done_when_doc": None,
        "sources": [
            "https://www.wien.gv.at/amtswege/anmeldebescheinigung-ewr-buerger-schweizer",
            "https://www.oesterreich.gv.at/themen/leben_in_oesterreich/aufenthalt.html",
        ],
    },
    "residence_permit_renewal": {
        "title": "Renew your residence permit",
        "why": "Non-EU students must renew the Aufenthaltsbewilligung before it expires.",
        "applies": "non_eu",
        "deadline_rule": "File no earlier than 3 months before the permit expires, and before it expires.",
        "documents": [
            "passport",
            "residence_permit",
            "photo",
            "meldezettel",
            "enrolment_confirmation",
            "study_success",
            "financial_proof",
            "health_insurance",
        ],
        "done_when_doc": None,
        "sources": [
            "https://www.wien.gv.at/zusammenleben/einwanderung",
            "https://www.oesterreich.gv.at/themen/leben_in_oesterreich/aufenthalt.html",
        ],
    },
    "bank_account": {
        "title": "Open a bank account",
        "why": "Rent, tuition and proof of funds usually need an Austrian account.",
        "applies": "everyone",
        "deadline_rule": "After the Meldezettel, before you have to pay rent or show funds.",
        "documents": ["passport", "meldezettel"],
        "done_when_doc": None,
        "sources": ["https://www.oesterreich.gv.at/themen/steuern_und_finanzen.html"],
    },
    "tuition_fee": {
        "title": "Pay the tuition fee",
        "why": "The university only treats you as enrolled after the fee (including the ÖH contribution) is paid.",
        "applies": "student",
        "deadline_rule": "By your university's payment deadline for the semester.",
        "documents": ["enrolment_confirmation"],
        "done_when_doc": None,
        "sources": ["https://www.oesterreich.gv.at/themen/bildung_und_neue_medien/universitaet.html"],
    },
    "id_austria": {
        "title": "Register ID Austria",
        "why": (
            "ID Austria is the login for Austrian online government services. "
            "You need a passport, a photo, a smartphone with the ID Austria app, and an Austrian phone number."
        ),
        "applies": "optional",
        "deadline_rule": "No fixed legal deadline. Free police appointments can be months away. AmtsBuddy checks one police station at a time (Floridsdorf for Olena) on the real Interior Ministry system and stops before Book.",
        "documents": ["passport", "photo"],
        "done_when_doc": None,
        "sources": [
            "https://www.oesterreich.gv.at/de/landingpages/Online_Terminvereinbarung",
            BMI_BOOKING,
        ],
    },
}

STEP_ORDER = [
    "meldezettel",
    "health_insurance",
    "eu_registration",
    "residence_permit_renewal",
    "bank_account",
    "tuition_fee",
]


def maps_link(query):
    return "https://www.google.com/maps/search/?api=1&query=" + quote(query)


def normalize_citizenship(value):
    text = (value or "").strip().lower().replace("-", " ").replace("_", " ")
    if "non" in text or "third" in text:
        return "non_eu"
    if text in ("at", "austria", "austrian", "österreich"):
        return "at"
    if any(word in text for word in ("eu", "eea", "swiss", "switzerland")):
        return "eu"
    return text


def normalize_role(value):
    text = (value or "").strip().lower()
    if "student" in text:
        return "student"
    return text or "other"


def parse_date(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def district_from_zip(zip_code):
    digits = "".join(ch for ch in str(zip_code or "") if ch.isdigit())
    if len(digits) != 4 or not digits.startswith("1"):
        return None
    number = int(digits[1:3])
    if 1 <= number <= 23:
        return number
    return None


def _add_months(start, months):
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def renewal_bounds(profile):
    """Earliest filing day and last day: 3 months before expiry, then the expiry itself."""
    permit = parse_date(profile.get("permit_valid_until"))
    if not permit:
        return None, None
    return _add_months(permit, -3), permit


def deadline_for(key, profile):
    move_in = parse_date(profile.get("move_in"))
    permit = parse_date(profile.get("permit_valid_until"))
    if key == "meldezettel" and move_in:
        return move_in + timedelta(days=3)
    if key == "eu_registration" and move_in:
        return _add_months(move_in, 4)
    if key == "residence_permit_renewal" and permit:
        return permit
    return None


def _iso(value):
    parsed = parse_date(value)
    if parsed:
        return parsed.isoformat()
    return None


def is_austrian(profile):
    citizenship = normalize_citizenship(profile.get("citizenship"))
    nationality = (profile.get("nationality") or "").strip().lower()
    return citizenship == "at" or nationality in ("austria", "austrian", "österreich")


def _ewr_office(district):
    if district in OFFICES["ma35_ewr_50"]["districts"]:
        return OFFICES["ma35_ewr_50"]
    if district in OFFICES["ma35_ewr_51"]["districts"]:
        return OFFICES["ma35_ewr_51"]
    return None


def office_for(key, profile):
    """Office that handles this step for the person's district."""
    district = district_from_zip(profile.get("address_zip"))
    if key == "eu_registration":
        office = _ewr_office(district) or OFFICES["ma35_ewr_51"]
        return _public_office(office, district)
    if key == "residence_permit_renewal":
        return _public_office(OFFICES["ma35_third_country"], district)
    if key == "health_insurance":
        return _public_office(OFFICES["oegk"], district)
    if key == "meldezettel":
        name = "Meldeservice (any Magistratisches Bezirksamt in Vienna)"
        if district:
            name = f"Meldeservice – Magistratisches Bezirksamt, {district}. Bezirk"
        return {
            "name": name,
            "address": f"{district}. Bezirk, Wien" if district else "Wien",
            "district": district,
            "opening_hours": "You can register at any Meldeservice in Vienna. See the city page for current hours.",
            "maps": maps_link(f"Magistratisches Bezirksamt {district or ''} Bezirk Wien"),
            "sources": STEPS["meldezettel"]["sources"],
        }
    if key == "bank_account":
        return {
            "name": "Any bank in Vienna",
            "address": "Wien",
            "district": district,
            "opening_hours": "Depends on the bank you choose.",
            "maps": maps_link("bank Wien"),
            "sources": STEPS["bank_account"]["sources"],
        }
    if key == "tuition_fee":
        university = profile.get("university") or "Your university"
        return {
            "name": university,
            "address": "Wien",
            "district": district,
            "opening_hours": "Ask the study service for the payment desk hours.",
            "maps": maps_link(university + " Wien"),
            "sources": STEPS["tuition_fee"]["sources"],
        }
    if key == "id_austria":
        return _id_austria_office(profile, district)
    return None


def _public_office(office, district):
    return {
        "name": office["name"],
        "address": office["address"],
        "district": district,
        "opening_hours": office["opening_hours"],
        "maps": maps_link(office["name"] + " " + office["address"]),
        "sources": list(office["sources"]),
    }


def _id_austria_office(profile, district):
    sources = list(STEPS["id_austria"]["sources"])
    if is_austrian(profile):
        return {
            "name": "Any Magistratisches Bezirksamt",
            "address": f"{district}. Bezirk, Wien" if district else "Wien",
            "district": district,
            "opening_hours": "8:00–11:30, no appointment.",
            "maps": maps_link(f"Magistratisches Bezirksamt {district or ''} Bezirk Wien"),
            "sources": sources,
            "who": "Austrian citizens register at a Bezirksamt without an appointment.",
        }
    nearest = "Floridsdorf" if district == 22 else None
    return {
        "name": "Landespolizeidirektion Wien – Polizeikommissariat",
        "address": "Wien",
        "district": district,
        "opening_hours": "By appointment. Free slots can be months away. AmtsBuddy checks one police station at a time (Floridsdorf for Olena) on the real Interior Ministry system and stops before Book.",
        "maps": maps_link("Polizeikommissariat Floridsdorf Wien" if nearest else "Landespolizeidirektion Wien"),
        "sources": sources,
        "booking_url": BMI_BOOKING,
        "stations": list(POLICE_STATIONS),
        "nearest": nearest,
        "who": "People who are not Austrian register at a police station of the Landespolizeidirektion Wien. There is no Donaustadt station.",
    }


def applies(key, citizenship, role):
    who = STEPS[key]["applies"]
    if who == "everyone":
        return True
    if who == "optional":
        return False
    if who == "student":
        return role == "student"
    return who == citizenship


def make_step(key, profile, already_done=None):
    spec = STEPS[key]
    already_done = already_done or []
    done = key in already_done
    deadline = deadline_for(key, profile)
    earliest = None
    if key == "residence_permit_renewal":
        earliest, deadline = renewal_bounds(profile)
    step = {
        "id": key,
        "title": spec["title"],
        "why": spec["why"],
        "status": "done" if done else "open",
        "done_by": "person" if done else None,
        "deadline": deadline.isoformat() if deadline else None,
        "deadline_rule": spec["deadline_rule"],
        "documents": list(spec["documents"]),
        "documents_have": [],
        "documents_missing": list(spec["documents"]),
        "warnings": [],
        "waiting_question": None,
        "requested_documents": [],
        "case_id": None,
        "note": None,
        "office": office_for(key, profile),
        "sources": list(spec["sources"]),
        "real_world": spec["done_when_doc"] is None,
    }
    if earliest:
        step["earliest_date"] = earliest.isoformat()
    return step


def _address_matches(document, profile):
    """A Meldebestätigung only counts for the address the person lives at now."""
    if document.get("type") != "meldezettel":
        return True
    recorded = (document.get("address") or "").lower()
    if not recorded:
        return True
    street = (profile.get("address_street") or "").lower()
    zip_code = str(profile.get("address_zip") or "")
    if zip_code and zip_code in recorded:
        return True
    return bool(street and street in recorded)


def _valid_today(document, today):
    until = parse_date(document.get("valid_until"))
    if document.get("valid_until") and until is None:
        return False
    if until is None:
        return True
    return until >= today


def _best_document(documents):
    def sort_key(document):
        until = parse_date(document.get("valid_until"))
        return until or date.max
    return max(documents, key=sort_key)


def split_documents(step, profile, vault, today):
    have = []
    missing = []
    warnings = []
    deadline = parse_date(step.get("deadline"))
    for doc_type in step.get("documents") or []:
        matches = [
            doc for doc in vault
            if doc.get("type") == doc_type and _valid_today(doc, today) and _address_matches(doc, profile)
        ]
        if not matches:
            missing.append(doc_type)
            stale = [
                doc for doc in vault
                if doc.get("type") == doc_type and doc.get("type") == "meldezettel" and not _address_matches(doc, profile)
            ]
            if stale:
                warnings.append({
                    "type": doc_type,
                    "warning": "This Meldebestätigung is for a different address, so it does not count.",
                })
            continue
        have.append(doc_type)
        chosen = _best_document(matches)
        until = parse_date(chosen.get("valid_until"))
        if until and deadline and until < deadline:
            warnings.append({
                "type": doc_type,
                "warning": f"Valid today, but it expires on {until.isoformat()}, before the deadline {deadline.isoformat()}.",
            })
    return have, missing, warnings


def _proof_present(proof, profile, vault, today):
    return any(
        doc.get("type") == proof and _valid_today(doc, today) and _address_matches(doc, profile)
        for doc in vault
    )


def apply_auto_rules(plan):
    """Proof in the vault closes a step. Paperwork the person must do themselves stays open."""
    profile = storage.get_profile()
    vault = storage.list_documents()
    today = datetime.now(config.TZ).date()
    for step in plan.get("steps") or []:
        spec = STEPS.get(step.get("id"))
        if not spec:
            continue
        have, missing, warnings = split_documents(step, profile, vault, today)
        step["documents_have"] = have
        step["documents_missing"] = missing
        step["warnings"] = warnings
        proof = spec.get("done_when_doc")
        status = step.get("status") or "open"
        if proof and _proof_present(proof, profile, vault, today):
            step["status"] = "done"
            step["documents_missing"] = []
            step["waiting_question"] = None
            continue
        if status == "done" and step.get("done_by") != "person":
            # The agent is not allowed to close a real-world step, and a proof step
            # is only done while the proof is actually in the vault.
            step["status"] = "docs_ready" if not missing else "open"
            continue
        if status == "done":
            continue
        if status == "slot_found":
            continue
        if not missing:
            step["status"] = "docs_ready"
            step["waiting_question"] = None
        elif status == "docs_ready":
            step["status"] = "open"


def add_step(key):
    spec = STEPS.get(key)
    if not spec:
        return {"ok": False, "error": f"Unknown step: {key}"}
    with storage.edit_plan() as plan:
        for step in plan.setdefault("steps", []):
            if step.get("id") == key:
                return {"ok": True, "already_present": True, "step": step}
        step = make_step(key, storage.get_profile())
        plan["steps"].append(step)
        apply_auto_rules(plan)
        return {"ok": True, "already_present": False, "step": step}


def lookup_rules(topic):
    text = (topic or "").strip().lower()
    found = None
    for key, spec in STEPS.items():
        if text == key or text in spec["title"].lower() or key.replace("_", " ") in text:
            found = key
            break
    if not found:
        for key in STEPS:
            if key.split("_")[0] in text:
                found = key
                break
    if not found:
        return {
            "ok": False,
            "error": "No rule in the knowledge base for that topic.",
            "sources": [],
        }
    spec = STEPS[found]
    profile = storage.get_profile()
    result = {
        "ok": True,
        "topic": found,
        "title": spec["title"],
        "why": spec["why"],
        "applies": spec["applies"],
        "deadline_rule": spec["deadline_rule"],
        "documents": [
            {"type": doc_type, **DOC_TYPES.get(doc_type, DOC_TYPES["other"])}
            for doc_type in spec["documents"]
        ],
        "done_when_doc": spec["done_when_doc"],
        "office": office_for(found, profile),
        "sources": list(spec["sources"]),
    }
    if found == "residence_permit_renewal":
        earliest, permit_end = renewal_bounds(profile)
        if earliest and permit_end:
            result["earliest_date"] = earliest.isoformat()
            result["deadline"] = permit_end.isoformat()
            if datetime.now(config.TZ).date() < earliest:
                result["answer"] = f"You cannot file yet. The earliest date is {earliest.strftime('%d.%m.%Y')}."
    return result
