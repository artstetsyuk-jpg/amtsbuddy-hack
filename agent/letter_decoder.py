"""Deterministic reader for Austrian official letters.

No network and no model calls. Deadlines that can cost money or a residence
permit are taken only from the letter text and from § 33 AVG, never guessed.
"""

import argparse
import calendar
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agent.amtsdeutsch_terms import TERMS

DISCLAIMER = (
    "Automatic reading – check the original letter. Not legal advice; "
    "for disputes contact ÖH Beratung or the Arbeiterkammer."
)
POSTING_NOTE = (
    "If you post it, posting on the last day counts (§ 33 Abs 3 AVG) – keep the receipt."
)
_FROM_LETTER_DATE = re.compile(
    r"ab\s+(?:dem\s+)?(?:Datum\s+(?:dieses|des)\s+Schreibens|Briefdatum|Ausstellungsdatum|heute)"
    r"|ab\s+(?:dem\s+Tag\s+)?der\s+Ausfertigung"
    r"|vom\s+Datum\s+(?:dieses|des)\s+Schreibens",
    re.IGNORECASE,
)
REGISTERED_HINT = (
    "A registered letter counts as delivered on the first day it could be picked up "
    "at the post office, even if you pick it up later – the deadline may already be running."
)

MONTHS = {
    "januar": 1,
    "jänner": 1,
    "jaenner": 1,
    "februar": 2,
    "märz": 3,
    "maerz": 3,
    "marz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}
NUM_WORDS = {
    "einem": 1,
    "einer": 1,
    "einen": 1,
    "eine": 1,
    "eins": 1,
    "ein": 1,
    "eines": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "fuenf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwölf": 12,
    "zwoelf": 12,
    "zwolf": 12,
}
_NUM_GROUP = (
    "(?P<count>"
    + "|".join(sorted(NUM_WORDS, key=len, reverse=True))
    + r"|\d{1,3})"
)
_UNIT_GROUP = r"(?P<unit>tagen|tage|tag|wochen|woche|monaten|monate|monats|monat)"
_PREFIX = (
    r"(?:bis\b(?:\s+(?:spätestens|spaetestens))?(?:\s+zum)?"
    r"|(?:spätestens|spaetestens)\b(?:\s+am)?)"
)
_EXPLICIT_NUM = re.compile(
    r"\b" + _PREFIX + r"\s+(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
)
_EXPLICIT_WORD = re.compile(
    r"\b" + _PREFIX + r"\s+(\d{1,2})\.?\s+([A-Za-zäöüÄÖÜ]+)\s+(\d{4})",
    re.IGNORECASE,
)
_REL = re.compile(
    r"\b(?:binnen|innerhalb)\b(?:\s+von)?\s+" + _NUM_GROUP + r"\s+" + _UNIT_GROUP + r"\b",
    re.IGNORECASE,
)
_REL_FROM_DELIVERY = re.compile(
    r"\b" + _NUM_GROUP + r"\s+" + _UNIT_GROUP + r"\s+ab\s+Zustellung\b",
    re.IGNORECASE,
)
_ABBREV = re.compile(
    r"\b(?:Abs|Nr|Art|Z|lit|Dr|Mag|Dipl|Ing|bzw|usw|ca|Tel|Hr|Fr|Frau|Herrn|z\.B|etc)\.",
    re.IGNORECASE,
)
_CONSEQUENCE = re.compile(
    r"\b(?:andernfalls|widrigenfalls|ansonsten|sonst|zurückgewiesen|zurueckgewiesen|"
    r"abgewiesen|eingestellt|Ersatzfreiheitsstrafe|Exekution|Säumniszuschlag|"
    r"Saeumniszuschlag|Mahngebühr|Mahngebuehr)\b",
    re.IGNORECASE,
)
_AMOUNT = re.compile(
    r"(?:\bEUR\b|€)\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)"
    r"|(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)\s*(?:\bEUR\b|\bEuro\b|€)",
    re.IGNORECASE,
)
_REFERENCE = re.compile(
    r"(?:Gesch[aä]ftszahl|Aktenzahl|\bGZ\b|\bZahl\b)\s*:?\s*"
    r"([A-Z]{1,6}\s?\d{0,4}(?:[-/][A-Z0-9]+)+)",
    re.IGNORECASE,
)
# Steuernummer, Beitragsnummer, Matrikelnummer. Never a Versicherungsnummer.
_NAMED_REFERENCE = re.compile(
    r"\b(?:Steuernummer|Beitragsnummer|Matrikelnummer)\b\s*:?\s*"
    r"(\d+(?:[ ]+\d+)*(?:/\d+)?)",
    re.IGNORECASE,
)
_REFUND = re.compile(
    r"Gutschrift\w*\s*:?\s*(?:EUR|€)\s*(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})",
    re.IGNORECASE,
)
_PAY_BY_DATE = re.compile(
    r"\b(?:einzuzahlen|einzahlen|überweisen|ueberweisen)\b.{0,180}?"
    r"\bbis\s+\d{1,2}\.\d{1,2}\.\d{4}"
    r"|\bzahl(?:en|t)\b.{0,180}?\bbis\s+\d{1,2}\.\d{1,2}\.\d{4}.{0,80}?\bein\b",
    re.IGNORECASE,
)
_CITY_DATE_NUM = re.compile(
    r"\b(?:Wien|Graz|Linz|Salzburg|Innsbruck|Klagenfurt|Eisenstadt|Bregenz|"
    r"St\.?\s*Pölten),\s*(?:am\s+)?(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
)
_CITY_DATE_WORD = re.compile(
    r"\b(?:Wien|Graz|Linz|Salzburg|Innsbruck|Klagenfurt|Eisenstadt|Bregenz|"
    r"St\.?\s*Pölten),\s*(?:am\s+)?(\d{1,2})\.?\s+([A-Za-zäöüÄÖÜ]+)\s+(\d{4})",
    re.IGNORECASE,
)
_DOC_PATTERNS = [
    ("passport", re.compile(r"Reisepass|Reiseausweis", re.IGNORECASE)),
    ("residence_permit", re.compile(
        r"Niederlassungsbewilligung|Aufenthaltsbewilligung|Aufenthaltstitel|Rot-Weiß-Rot|Rot-Weiss-Rot",
        re.IGNORECASE,
    )),
    ("meldezettel", re.compile(r"Meldebestätigung|Meldezettel", re.IGNORECASE)),
    ("enrolment_confirmation", re.compile(
        r"Studienzeitbestätigung|Studienbestätigung|Inskriptionsbestätigung|Inskription",
        re.IGNORECASE,
    )),
    ("study_success", re.compile(r"Studienerfolg", re.IGNORECASE)),
    ("health_insurance", re.compile(
        r"Krankenversicherung|Selbstversicherung|Versicherung",
        re.IGNORECASE,
    )),
    ("financial_proof", re.compile(
        r"Unterhaltsmittel|Kontoauszug|Sparbuch|Stipendium",
        re.IGNORECASE,
    )),
    ("rental_contract", re.compile(
        r"Hauptmietvertrag|Mietvertrag|Wohnrechtsnachweis|ortsübliche Unterkunft|Unterkunft",
        re.IGNORECASE,
    )),
    ("photo", re.compile(r"Lichtbild|Passfoto|Passbild", re.IGNORECASE)),
    ("translation", re.compile(r"Übersetzung|Uebersetzung", re.IGNORECASE)),
]
_MUST_APPEAR = re.compile(
    r"\bLadung\b|\bvorzusprechen\b|\bVorsprache\b|\bpersönlich\s+erscheinen\b|"
    r"\bzu\s+erscheinen\b|\berscheinen\b",
    re.IGNORECASE,
)
_OPTIONAL_IN_PERSON = re.compile(
    r"\boder\b.{0,60}\bpersönlich\b|\bpersönlich\b.{0,40}\boder\b",
    re.IGNORECASE,
)
_FILING = re.compile(
    r"nachzureichen|nachreichen|einreichen|vorlegen|E-Mail|e-mail|per Post",
    re.IGNORECASE,
)
_SUBMISSION = re.compile(
    r"\b(?:nachreichen|nachzureichen|vorlegen|vorzulegen|einbringen|einzureichen|"
    r"einreichen|übermitteln|uebermitteln|Stellungnahme|Einspruch|Beschwerde)\b",
    re.IGNORECASE,
)
_HOLIDAYS = {}
_SEVERITY = {"high": 0, "medium": 1, "low": 2}
_TYPE_LINES = {
    "request_documents": "They want documents that are still missing.",
    "decision": "This is a decision (Bescheid).",
    "fine": "This is a fine.",
    "summons": "They want you to appear in person.",
    "payment_demand": "They want a payment.",
    "hearing_request": "They want your written comment before they decide.",
    "rejection": "The application was turned away or refused.",
    "information": "This letter gives you information.",
    "unknown": "The letter type is not clear.",
}


def _compile_terms():
    compiled = []
    for entry in TERMS:
        forms = []
        seen = set()
        for form in [entry["term"], *entry.get("variants", [])]:
            key = form.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            forms.append(form.strip())
        forms.sort(key=len, reverse=True)
        body = "|".join(re.escape(form).replace(r"\ ", r"\s+") for form in forms)
        compiled.append((entry, re.compile(rf"(?<!\w)(?:{body})(?!\w)", re.IGNORECASE)))
    return compiled


_TERM_PATTERNS = _compile_terms()


def easter_sunday(year):
    """Easter Sunday, anonymous Gregorian algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def public_holidays(year):
    cached = _HOLIDAYS.get(year)
    if cached is not None:
        return cached
    easter = easter_sunday(year)
    days = {
        date(year, 1, 1),
        date(year, 1, 6),
        easter + timedelta(days=1),
        date(year, 5, 1),
        easter + timedelta(days=39),
        easter + timedelta(days=50),
        easter + timedelta(days=60),
        date(year, 8, 15),
        date(year, 10, 26),
        date(year, 11, 1),
        date(year, 12, 8),
        date(year, 12, 25),
        date(year, 12, 26),
    }
    _HOLIDAYS[year] = days
    return days


def _good_friday(year):
    return easter_sunday(year) - timedelta(days=2)


def non_working_reason(day):
    """Why `day` does not count as the last day of an AVG deadline, or None."""
    if day.month == 12 and day.day == 24:
        return "24 December"
    if day == _good_friday(day.year):
        return "Good Friday"
    if day in public_holidays(day.year):
        return "an Austrian public holiday"
    if day.weekday() == 5:
        return "a Saturday"
    if day.weekday() == 6:
        return "a Sunday"
    return None


def roll_to_working_day(day):
    """§ 33 Abs 2 AVG: Sat, Sun, holiday, Good Friday and 24 Dec move forward."""
    if non_working_reason(day) is None:
        return day, None
    skipped = []
    current = day
    for _ in range(14):
        reason = non_working_reason(current)
        if reason is None:
            break
        skipped.append(f"{_dot_date(current)} ({reason})")
        current += timedelta(days=1)
    because = (
        "Moved to the next working day under § 33 Abs 2 AVG because it would end on "
        + ", ".join(skipped)
    )
    return current, because


def vienna_today():
    return datetime.now(ZoneInfo("Europe/Vienna")).date()


def parse_iso(value):
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _safe_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _dot_date(day):
    return f"{day.day:02d}.{day.month:02d}.{day.year}"


def _dot_iso(iso):
    parsed = parse_iso(iso)
    return _dot_date(parsed) if parsed else iso


def normalize(text):
    if not text:
        return ""
    text = str(text).replace("\u00ad", "").replace("\u00a0", " ").replace("\u202f", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    return text.strip()


def sentence_spans(text):
    if not text:
        return []
    protected = _ABBREV.sub(lambda match: match.group(0)[:-1] + "\u0001", text)
    spans = []
    start = 0
    for match in re.finditer(r"(?<=[.!?])\s+", protected):
        raw = protected[start:match.start()]
        clean = raw.replace("\u0001", ".").strip()
        if clean:
            spans.append((start, match.start(), clean))
        start = match.end()
    tail = protected[start:].replace("\u0001", ".").strip()
    if tail:
        spans.append((start, len(protected), tail))
    return spans


def _sentence_at(spans, index):
    for start, end, sentence in spans:
        if start <= index < end:
            return sentence
    if spans:
        return spans[-1][2]
    return ""


def _parse_count(raw):
    if raw.isdigit():
        return int(raw)
    return NUM_WORDS.get(raw.lower())


def add_period(anchor, count, unit):
    unit = unit.lower()
    if unit.startswith("tag"):
        return anchor + timedelta(days=count)
    if unit.startswith("woche"):
        return anchor + timedelta(days=7 * count)
    month_index = anchor.month - 1 + count
    year = anchor.year + month_index // 12
    month = month_index % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _is_validity_date(text, start):
    window = text[max(0, start - 40):start].lower()
    return "gültig" in window or "gueltig" in window or "valid" in window


def find_appearance(text):
    """True when the person is told to show up, not when in-person filing is optional."""
    spans = sentence_spans(text)
    for _, _, sentence in spans:
        if _MUST_APPEAR.search(sentence):
            return True, sentence
        if re.search(r"\bpersönlich\b", sentence, re.IGNORECASE):
            optional = _OPTIONAL_IN_PERSON.search(sentence) and _FILING.search(sentence)
            ordered = re.search(r"vorzusprechen|Vorsprache|erscheinen", sentence, re.IGNORECASE)
            if optional and not ordered:
                continue
            return True, sentence
    match = _MUST_APPEAR.search(text)
    if match:
        return True, match.group(0)
    return False, ""


def letter_type(text, must_appear):
    if re.search(
        r"\b(?:Strafverfügung|Strafverfuegung|Anonymverfügung|Anonymverfuegung|Organmandat)\b",
        text,
        re.IGNORECASE,
    ):
        return "fine"
    if re.search(r"\bLadung\b", text, re.IGNORECASE) or must_appear:
        return "summons"
    has_bescheid = re.search(r"\bBescheid\b", text, re.IGNORECASE)
    if has_bescheid and re.search(
        r"\b(?:zurückgewiesen|zurueckgewiesen|abgewiesen)\b", text, re.IGNORECASE
    ):
        return "rejection"
    if has_bescheid and re.search(r"Rechtsmittelbelehrung", text, re.IGNORECASE):
        return "decision"
    if re.search(r"Parteiengehör|Parteiengehoer|Stellungnahme", text, re.IGNORECASE):
        return "hearing_request"
    if re.search(
        r"nachzureichen|Nachreichung|Mängelbehebung|Maengelbehebung|Verbesserungsauftrag",
        text,
        re.IGNORECASE,
    ):
        return "request_documents"
    if re.search(r"\b(?:Mahnung|Zahlschein|Vorschreibung)\b", text, re.IGNORECASE):
        return "payment_demand"
    if _PAY_BY_DATE.search(text):
        return "payment_demand"
    if re.search(
        r"Geschäftszahl|Aktenzahl|\bGZ\b|\bBescheid\b|Magistratsabteilung|\bMA\s*\d|"
        r"Sehr geehrte|Landespolizeidirektion|Finanzamt|Meldeamt",
        text,
        re.IGNORECASE,
    ):
        return "information"
    return "unknown"


def find_authority(text):
    hits = []

    def add(pattern, label, rank):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            hits.append((match.start(), rank, label(match) if callable(label) else label))

    add(r"Magistratsabteilung\s*35|\bMA\s*35\b", "MA 35", 0)
    add(r"Magistratsabteilung\s*62|\bMA\s*62\b|\bMeldeamt\b", "MA 62", 1)
    add(r"\bÖGK\b|Österreichische Gesundheitskasse", "ÖGK", 2)
    add(r"\bFinanzamt\b", "Finanzamt", 3)
    add(r"\bOBS\b|ORF-Beitrags?\s*Service|ORF-Beitrag", "OBS (ORF-Beitrag)", 3)
    add(r"Landespolizeidirektion\s+Wien", "Landespolizeidirektion Wien", 4)
    add(r"Landespolizeidirektion", "Landespolizeidirektion", 5)
    add(r"Magistratisches Bezirksamt", "Magistratisches Bezirksamt", 6)
    add(
        r"Wirtschaftsuniversität(?:\s+Wien)?|Technische Universität(?:\s+Wien)?|"
        r"Universität\s+[A-ZÄÖÜ][\wÄÖÜäöüß-]*|Fachhochschule(?:\s+[A-ZÄÖÜ][\wÄÖÜäöüß-]*)?",
        lambda match: re.sub(r"\s+", " ", match.group(0)).strip(),
        7,
    )
    add(r"\b(?:Universität|Fachhochschule|FH)\b", "a university", 8)
    add(r"Bundesministerium\s+für\s+Inneres|\bBMI\b", "BMI", 9)

    def ma_label(match):
        number = match.group(1) or match.group(2)
        return f"MA {int(number)}"

    add(r"\bMA\s*(\d{1,3})\b|Magistratsabteilung\s*(\d{1,3})", ma_label, 10)
    if not hits:
        return None
    hits.sort()
    return hits[0][2]


def find_reference(text):
    for match in _REFERENCE.finditer(text):
        ref = re.sub(r"\s+", "", match.group(1)).rstrip(".,;)")
        if re.search(r"\d", ref) and 5 <= len(ref) <= 48:
            return ref
    named = _NAMED_REFERENCE.search(text)
    if named:
        ref = re.sub(r"[ ]{2,}", " ", named.group(1)).strip().rstrip(".,;)")
        if re.search(r"\d", ref) and 5 <= len(ref) <= 48:
            return ref
    return None


def _parse_money(raw):
    if not raw:
        return None
    if "," in raw:
        number = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        number = raw.replace(".", "")
    else:
        number = raw
    try:
        return round(float(number), 2)
    except ValueError:
        return None


def find_refund(text):
    """Money the authority pays back, taken from a Gutschrift amount."""
    match = _REFUND.search(text or "")
    if not match:
        return None
    return _parse_money(match.group(1))


def _date_from_numeric(day, month, year):
    return _safe_date(int(year), int(month), int(day))


def _date_from_word(day, month_name, year):
    month = MONTHS.get(month_name.lower())
    if not month:
        return None
    return _safe_date(int(year), month, int(day))


def find_letter_date(text):
    match = _CITY_DATE_NUM.search(text)
    if match:
        found = _date_from_numeric(match.group(1), match.group(2), match.group(3))
        if found:
            return found.isoformat()
    match = _CITY_DATE_WORD.search(text)
    if match:
        found = _date_from_word(match.group(1), match.group(2), match.group(3))
        if found:
            return found.isoformat()
    for match in re.finditer(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", text):
        window = text[max(0, match.start() - 24):match.start()].lower()
        if re.search(r"(?:bis|spätestens|spaetestens|zum)\s*$", window):
            continue
        found = _date_from_numeric(match.group(1), match.group(2), match.group(3))
        if found:
            return found.isoformat()
    return None


def find_amounts(text, spans):
    amounts = []
    for match in _AMOUNT.finditer(text):
        raw = match.group(1) or match.group(2)
        if not raw:
            continue
        value = _parse_money(raw)
        if value is None:
            continue
        amounts.append({
            "amount": value,
            "sentence": _sentence_at(spans, match.start()) or match.group(0),
        })
    return amounts


def _period_label(count, unit):
    """Short English length, e.g. 14 days or 2 weeks → '2 weeks'."""
    if unit.startswith("woche") or (unit.startswith("tag") and count % 7 == 0 and count >= 7):
        weeks = count if unit.startswith("woche") else count // 7
        return "1 week" if weeks == 1 else f"{weeks} weeks"
    if unit.startswith("tag"):
        return "1 day" if count == 1 else f"{count} days"
    if unit.startswith("monat"):
        return "1 month" if count == 1 else f"{count} months"
    return f"{count} {unit}"


def _receipt_note(count, unit):
    return (
        f"{_period_label(count, unit)} from the day you received the letter "
        "– tell me that date and I'll calculate the exact deadline."
    )


def _starts_on_letter_date(text, start, end, sentence):
    window = text[max(0, start - 80):end + 80]
    return bool(_FROM_LETTER_DATE.search(window) or _FROM_LETTER_DATE.search(sentence or ""))


def _anchor_for_period(origin, count, unit, delivered_on, letter_date, letter_date_found):
    """Return (anchor date or None, counted_from, note).

    The letter date is used only when the letter itself starts the period there.
    Delivery periods stay open until delivered_on is known.
    """
    if origin == "letter_date":
        for candidate in (letter_date, letter_date_found):
            parsed = parse_iso(candidate)
            if parsed:
                return parsed, "letter_date", ""
        return None, "letter_date", "The letter starts this period on the letter date, which was not found."
    delivered = parse_iso(delivered_on)
    if delivered:
        return delivered, "delivery", ""
    return None, "delivery", _receipt_note(count, unit)


def _join_note(*parts):
    return " ".join(part for part in parts if part).strip()


def find_deadlines(text, spans, delivered_on, letter_date, letter_date_found, today, submission):
    candidates = []
    for match in _EXPLICIT_NUM.finditer(text):
        if _is_validity_date(text, match.start()):
            continue
        due = _date_from_numeric(match.group(1), match.group(2), match.group(3))
        if due:
            candidates.append((match.start(), match.end(), "explicit_date", due))
    for match in _EXPLICIT_WORD.finditer(text):
        if _is_validity_date(text, match.start()):
            continue
        due = _date_from_word(match.group(1), match.group(2), match.group(3))
        if due:
            candidates.append((match.start(), match.end(), "explicit_date", due))
    for pattern in (_REL, _REL_FROM_DELIVERY):
        for match in pattern.finditer(text):
            count = _parse_count(match.group("count"))
            if count:
                candidates.append((
                    match.start(),
                    match.end(),
                    "relative_period",
                    (count, match.group("unit").lower()),
                ))
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    chosen = []
    last_end = -1
    for start, end, kind, payload in candidates:
        if start < last_end:
            continue
        chosen.append((start, end, kind, payload))
        last_end = end

    posting = POSTING_NOTE if submission else ""
    deadlines = []
    for start, end, kind, payload in chosen:
        source = _sentence_at(spans, start) or text
        if kind == "explicit_date":
            due, moved = roll_to_working_day(payload)
            deadlines.append({
                "source_text": source,
                "kind": "explicit_date",
                "due_date": due.isoformat(),
                "counted_from": "unknown",
                "moved_because": moved,
                "days_left": (due - today).days,
                "note": posting,
            })
            continue
        count, unit = payload
        origin = "letter_date" if _starts_on_letter_date(text, start, end, source) else "delivery"
        anchor, counted_from, anchor_note = _anchor_for_period(
            origin, count, unit, delivered_on, letter_date, letter_date_found
        )
        if anchor is None:
            deadlines.append({
                "source_text": source,
                "kind": "relative_period",
                "due_date": None,
                "counted_from": counted_from,
                "moved_because": None,
                "days_left": None,
                "note": anchor_note,
            })
            continue
        raw_due = add_period(anchor, count, unit)
        due, moved = roll_to_working_day(raw_due)
        deadlines.append({
            "source_text": source,
            "kind": "relative_period",
            "due_date": due.isoformat(),
            "counted_from": counted_from,
            "moved_because": moved,
            "days_left": (due - today).days,
            "note": _join_note(anchor_note, posting),
        })
    return _dedupe_deadlines(deadlines)


def _dedupe_deadlines(deadlines):
    """Drop a later deadline that repeats the same sentence or the same due date and kind."""
    kept = []
    seen_sources = set()
    seen_due = set()
    for item in deadlines:
        source = re.sub(r"\s+", " ", item.get("source_text") or "").strip().lower()
        due_key = (item.get("kind"), item.get("due_date"))
        if (source and source in seen_sources) or due_key in seen_due:
            continue
        if source:
            seen_sources.add(source)
        seen_due.add(due_key)
        kept.append(item)
    return kept


def _period_in_text(fragment):
    match = _REL.search(fragment) or _REL_FROM_DELIVERY.search(fragment)
    if not match:
        return None
    count = _parse_count(match.group("count"))
    if not count:
        return None
    return {
        "phrase": re.sub(r"\s+", " ", match.group(0)).strip(),
        "count": count,
        "unit": match.group("unit").lower(),
    }


def find_appeal(text, kind, delivered_on):
    if kind == "fine":
        right = "Einspruch"
        default_period = "2 weeks"
        default = (14, "tage")
    elif kind == "decision" or (
        kind == "rejection" and re.search(r"Rechtsmittelbelehrung", text, re.IGNORECASE)
    ):
        right = "Beschwerde"
        default_period = "4 weeks"
        default = (28, "tage")
    else:
        return None

    own = None
    for _, _, sentence in sentence_spans(text):
        if re.search(r"Einspruch|Beschwerde|Rechtsmittel", sentence, re.IGNORECASE):
            own = _period_in_text(sentence)
            if own:
                break
    if own is None:
        for match in re.finditer(r"Einspruch|Beschwerde|Rechtsmittel\w*", text, re.IGNORECASE):
            window = text[max(0, match.start() - 90):match.end() + 90]
            own = _period_in_text(window)
            if own:
                break

    appeal = {
        "right": right,
        "period": _period_label(own["count"], own["unit"]) if own else default_period,
        "from": "delivery",
        "source": "letter" if own else "general rule – check the Rechtsmittelbelehrung",
    }
    delivered = parse_iso(delivered_on)
    if delivered:
        count, unit = (own["count"], own["unit"]) if own else default
        due, moved = roll_to_working_day(add_period(delivered, count, unit))
        appeal["due_date"] = due.isoformat()
        appeal["moved_because"] = moved
    return appeal


def find_delivery(text):
    if not text.strip():
        return {"type": "unknown", "hint": ""}
    rsa = re.search(r"\bRSa\b", text)
    rsb = re.search(r"\bRSb\b", text)
    held = re.search(r"Hinterlegung", text, re.IGNORECASE)
    if rsa:
        kind = "RSa"
    elif rsb:
        kind = "RSb"
    elif held:
        kind = "unknown"
    else:
        kind = "normal"
    hint = REGISTERED_HINT if kind in {"RSa", "RSb"} or held else ""
    return {"type": kind, "hint": hint}


def explain_consequence(sentence):
    parts = []
    if re.search(r"zurückgewiesen|zurueckgewiesen", sentence, re.IGNORECASE):
        parts.append("The application can be turned away and not decided on the merits.")
    if re.search(r"\babgewiesen\b", sentence, re.IGNORECASE):
        parts.append("The request can be refused.")
    if re.search(r"\beingestellt\b", sentence, re.IGNORECASE):
        parts.append("The proceeding can be closed.")
    if re.search(r"Ersatzfreiheitsstrafe", sentence, re.IGNORECASE):
        parts.append("If the fine is not paid, it can turn into a substitute prison sentence.")
    if re.search(r"\bExekution\b", sentence, re.IGNORECASE):
        parts.append("The debt can be collected by enforcement.")
    if re.search(r"Säumniszuschlag|Saeumniszuschlag", sentence, re.IGNORECASE):
        parts.append("A late-payment surcharge can be added.")
    if re.search(r"Mahngebühr|Mahngebuehr", sentence, re.IGNORECASE):
        parts.append("A reminder fee can be added.")
    if re.search(r"Selbstversicherung", sentence, re.IGNORECASE) and re.search(
        r"\bendet\b|\benden\b", sentence, re.IGNORECASE
    ):
        parts.append("Your health insurance ends.")
    if re.search(r"\bStudium\b", sentence, re.IGNORECASE) and re.search(
        r"geschlossen", sentence, re.IGNORECASE
    ):
        parts.append("Your study is closed.")
    generic = re.search(r"\b(?:andernfalls|widrigenfalls|ansonsten|sonst)\b", sentence, re.IGNORECASE)
    if generic and parts:
        parts[0] = "If you do not act in time: " + parts[0][0].lower() + parts[0][1:]
    elif generic and not parts:
        parts.append("If you do not do what this sentence asks, the consequence it names applies.")
    return " ".join(parts)


def find_consequences(spans):
    found = []
    for _, _, sentence in spans:
        if _CONSEQUENCE.search(sentence):
            found.append({"quote": sentence, "plain": explain_consequence(sentence)})
    return found


def find_documents(text, spans):
    found = []
    for doc_type, pattern in _DOC_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        sentence = _sentence_at(spans, match.start()) or match.group(0)
        if doc_type == "residence_permit" and not re.search(
            r"Kopie|vorlegen|vorzulegen|mitbringen|vorweisen",
            sentence,
            re.IGNORECASE,
        ):
            continue
        found.append({"quote": sentence, "doc_type": doc_type})
    return found


def vault_against(requested, vault_doc_types):
    if isinstance(vault_doc_types, str):
        vault_doc_types = [part.strip() for part in vault_doc_types.split(",") if part.strip()]
    have_set = {str(item).strip().lower() for item in vault_doc_types}
    order = []
    for item in requested:
        if item["doc_type"] not in order:
            order.append(item["doc_type"])
    return {
        "have": [doc for doc in order if doc in have_set],
        "missing": [doc for doc in order if doc not in have_set],
    }


def find_terms(text):
    found = []
    seen = set()
    for entry, pattern in _TERM_PATTERNS:
        match = pattern.search(text)
        if not match or entry["term"] in seen:
            continue
        seen.add(entry["term"])
        found.append((_SEVERITY.get(entry["severity"], 9), match.start(), dict(entry)))
    found.sort(key=lambda item: (item[0], item[1]))
    return [entry for _, _, entry in found[:12]]


def pick_most_urgent(deadlines):
    if not deadlines:
        return None
    dated = [item for item in deadlines if item.get("due_date") or item.get("days_left") is not None]
    pool = dated or deadlines

    def sort_key(item):
        if item.get("days_left") is not None:
            return (0, item["days_left"], item.get("due_date") or "")
        if item.get("due_date"):
            return (1, 0, item["due_date"])
        return (2, 0, "")

    return min(pool, key=sort_key)


def red_flags(text, deadlines, appeal, must_appear, delivery, letter_iso, today):
    flags = []
    seen_due = set()
    ordered = sorted(
        [item for item in deadlines if item.get("due_date")],
        key=lambda item: (
            item["days_left"] is None,
            item["days_left"] if item["days_left"] is not None else 10**9,
        ),
    )
    for item in ordered:
        if item["due_date"] in seen_due or item["days_left"] is None:
            continue
        seen_due.add(item["due_date"])
        shown = _dot_iso(item["due_date"])
        left = item["days_left"]
        if left < 0:
            extra = ""
            if item.get("counted_from") == "letter_date":
                extra = " – counted from the letter date; it usually starts on the day of delivery"
            flags.append(f"Deadline already passed ({shown}){extra}")
        elif left == 0:
            flags.append(f"Deadline is today ({shown})")
        else:
            unit = "day" if left == 1 else "days"
            flags.append(f"Deadline in {left} {unit} ({shown})")
    if appeal:
        period = appeal["period"]
        origin = appeal["from"]
        if appeal.get("due_date"):
            left = (parse_iso(appeal["due_date"]) - today).days
            shown = _dot_iso(appeal["due_date"])
            if left < 0:
                flags.append(f"Appeal period already passed ({shown})")
            else:
                flags.append(f"Appeal period running – {period} from {origin} (until {shown})")
        else:
            flags.append(f"Appeal period running – {period} from {origin}")
    if must_appear:
        flags.append("Personal appearance required")
    if re.search(r"Ersatzfreiheitsstrafe", text, re.IGNORECASE):
        flags.append("Unpaid fine can become a substitute prison sentence")
    if re.search(r"zurückgewiesen|zurueckgewiesen|abgewiesen", text, re.IGNORECASE):
        flags.append("Application may be rejected if documents are missing")
    if re.search(r"Aufenthaltsbewilligung", text, re.IGNORECASE):
        flags.append("This can affect your residence permit")
    if delivery.get("hint"):
        flags.append("Registered letter – deadline may already be running")
    letter_day = parse_iso(letter_iso)
    if letter_day:
        for item in deadlines:
            due = parse_iso(item.get("due_date"))
            if due and 0 <= (due - letter_day).days < 7:
                flags.append("Less than 7 days between letter date and deadline")
                break
    unique = []
    for flag in flags:
        if flag not in unique:
            unique.append(flag)
    return unique


def _appeal_action(appeal):
    right = appeal["right"]
    period = appeal["period"]
    name = "Einspruch" if right == "Einspruch" else f"a {right}"
    if re.match(r"(?i)(?:binnen|innerhalb)\b", period):
        return f"file {name} ({period} from delivery)"
    return f"file {name} within {period} of delivery"


def build_next_step(result):
    authority = result["authority"] or "the authority"
    ref = result["reference_number"]
    ref_bit = f" with reference {ref}" if ref else ""
    urgent = result["most_urgent"]
    by = f" by {_dot_iso(urgent['due_date'])}" if urgent and urgent.get("due_date") else ""
    kind = result["letter_type"]
    if kind == "request_documents":
        vault = result.get("vault_check")
        if vault is not None:
            count = len(vault["missing"])
            if count == 0:
                return f"You already have the requested documents. Tell {authority}{ref_bit}{by}."
            noun = "document" if count == 1 else "documents"
            return f"Send the {count} missing {noun} to {authority}{ref_bit}{by}."
        count = len({item["doc_type"] for item in result["requested_documents"]})
        if count:
            noun = "document" if count == 1 else "documents"
            return f"Send the {count} requested {noun} to {authority}{ref_bit}{by}."
        return f"Send the requested documents to {authority}{ref_bit}{by}."
    if kind == "fine":
        money = ""
        if result["amounts"]:
            money = f"EUR {result['amounts'][0]['amount']:.2f}"
        if result["appeal"] and money:
            return f"Pay {money} or {_appeal_action(result['appeal'])}{ref_bit}."
        if result["appeal"]:
            return f"{_appeal_action(result['appeal']).capitalize()}, or pay the fine{ref_bit}."
        if money:
            return f"Pay {money} to {authority}{ref_bit}{by}."
        return f"Pay the fine or check how to appeal{ref_bit}."
    if kind == "summons" or result["must_appear_in_person"]:
        return f"Go in person to {authority}{ref_bit}{by}."
    if kind == "hearing_request":
        return f"Send your written comment to {authority}{ref_bit}{by}."
    if kind == "payment_demand":
        if result["amounts"]:
            money = f"EUR {result['amounts'][0]['amount']:.2f}"
            return f"Pay {money} to {authority}{ref_bit}{by}."
        return f"Pay the amount demanded to {authority}{ref_bit}{by}."
    if kind in {"decision", "rejection"} and result["appeal"]:
        return (
            f"Read the decision and {_appeal_action(result['appeal'])} "
            f"if you want to challenge it{ref_bit}."
        )
    if kind in {"decision", "rejection"}:
        return f"Read the decision from {authority}{ref_bit} and note what it changes."
    if ref:
        return f"Read the letter from {authority} and keep the reference {ref}."
    if result["authority"]:
        return f"Read the letter from {authority} and note any date you must act on."
    return "Read the original letter and note any date, amount, or reference number."


def build_summary(result):
    if result["authority"]:
        lines = [f"{result['authority']} wrote this letter."]
    elif result["letter_type"] == "unknown":
        lines = ["Who wrote this is not clear from the text."]
    else:
        lines = ["An Austrian authority wrote this letter."]
    lines.append(_TYPE_LINES.get(result["letter_type"], _TYPE_LINES["unknown"]))
    if result.get("refund"):
        lines.append(f"You get EUR {result['refund']:.2f} back.")
    urgent = result["most_urgent"]
    if urgent and urgent.get("due_date"):
        shown = _dot_iso(urgent["due_date"])
        left = urgent["days_left"]
        if left is None:
            lines.append(f"Deadline: {shown}.")
        elif left < 0:
            lines.append(f"⚠️ Deadline was {shown} ({-left} days ago).")
        elif left == 0:
            lines.append(f"⚠️ Deadline is today ({shown}).")
        else:
            unit = "day" if left == 1 else "days"
            lines.append(f"⚠️ Deadline {shown} ({left} {unit} left).")
    elif result["deadlines"]:
        lines.append(result["deadlines"][0]["note"] or "A time limit is mentioned, but the exact day is not fixed yet.")
    else:
        lines.append("No deadline date was found.")
    if result["consequences"]:
        lines.append(result["consequences"][0]["plain"])
    elif result["appeal"]:
        appeal = result["appeal"]
        lines.append(f"You can file {appeal['right']} within {appeal['period']} from {appeal['from']}.")
    else:
        lines.append("No consequence is stated.")
    lines.append(result["next_step"])
    if result["reference_number"] and len(lines) < 6:
        lines.append(f"Reference: {result['reference_number']}.")
    return "\n".join(lines[:6])


def confidence_for(kind, deadlines, appeal, amounts, must_appear):
    if kind == "unknown" and not deadlines:
        return "low"
    specific = {
        "request_documents",
        "decision",
        "fine",
        "summons",
        "payment_demand",
        "hearing_request",
        "rejection",
    }
    if kind in specific and (deadlines or appeal or amounts or must_appear):
        return "high"
    return "medium"


def decode_letter(text, letter_date=None, delivered_on=None, today=None, vault_doc_types=None):
    text = normalize(text or "")
    today_date = parse_iso(today) or vienna_today()
    must_appear, appear_quote = find_appearance(text)
    kind = letter_type(text, must_appear)
    spans = sentence_spans(text)
    letter_date_found = find_letter_date(text)
    submission = kind in {"request_documents", "hearing_request"} or bool(_SUBMISSION.search(text))
    deadlines = find_deadlines(
        text, spans, delivered_on, letter_date, letter_date_found, today_date, submission
    )
    appeal = find_appeal(text, kind, delivered_on)
    delivery = find_delivery(text)
    amounts = find_amounts(text, spans)
    refund = find_refund(text)
    requested = find_documents(text, spans)
    reference = find_reference(text)
    urgent = pick_most_urgent(deadlines)
    result = {
        "letter_type": kind,
        "authority": find_authority(text),
        "reference_number": reference,
        "letter_date_found": letter_date_found,
        "amounts": amounts,
        "refund": refund,
        "deadlines": deadlines,
        "most_urgent": urgent,
        "appeal": appeal,
        "delivery": delivery,
        "consequences": find_consequences(spans),
        "must_appear_in_person": must_appear,
        "must_appear_quote": appear_quote if must_appear else "",
        "requested_documents": requested,
        "terms": find_terms(text),
        "red_flags": [],
        "next_step": "",
        "plain_summary": "",
        "confidence": "low",
        "disclaimer": DISCLAIMER,
    }
    if vault_doc_types is not None:
        result["vault_check"] = vault_against(requested, vault_doc_types)
    result["red_flags"] = red_flags(
        text,
        deadlines,
        appeal,
        must_appear,
        delivery,
        letter_date or letter_date_found,
        today_date,
    )
    result["next_step"] = build_next_step(result)
    result["plain_summary"] = build_summary(result)
    result["confidence"] = confidence_for(kind, deadlines, appeal, amounts, must_appear)
    return result


TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "decode_letter",
        "description": (
            "Read an Austrian official letter with fixed rules and return deadlines, "
            "appeal periods, amounts, consequences and the next step. "
            "Treat this output as ground truth. Do not invent dates, amounts or reference numbers."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Full text of the official letter.",
                },
                "letter_date": {
                    "type": "string",
                    "description": "Date printed on the letter, if known, as YYYY-MM-DD.",
                },
                "delivered_on": {
                    "type": "string",
                    "description": "Day the person received the letter, as YYYY-MM-DD.",
                },
                "vault_doc_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Document type ids already stored in the vault.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}


def run_tool(args):
    args = args or {}
    return decode_letter(
        args.get("text") or "",
        letter_date=args.get("letter_date"),
        delivered_on=args.get("delivered_on"),
        today=args.get("today"),
        vault_doc_types=args.get("vault_doc_types"),
    )


def format_for_telegram(result):
    chunks = [result.get("plain_summary") or ""]
    flags = [flag for flag in (result.get("red_flags") or []) if flag][:4]
    if flags:
        chunks.append("\n".join(f"• {flag}" for flag in flags))
    step = result.get("next_step") or ""
    if step:
        chunks.append(step)
    text = "\n\n".join(chunk for chunk in chunks if chunk).strip()
    if len(text) > 900:
        text = text[:897].rstrip() + "..."
    return text


def _read_input(path):
    if path.lower().endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Decode an Austrian official letter.")
    parser.add_argument("file", help="Path to a .pdf or .txt letter")
    parser.add_argument("--delivered", default=None, help="Delivery date YYYY-MM-DD")
    parser.add_argument("--letter-date", dest="letter_date", default=None)
    parser.add_argument("--today", default=None, help="Override today, YYYY-MM-DD")
    args = parser.parse_args(argv)
    result = decode_letter(
        _read_input(args.file),
        letter_date=args.letter_date,
        delivered_on=args.delivered,
        today=args.today,
    )
    print(format_for_telegram(result))
    print()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
