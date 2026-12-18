"""Verified Vienna facts with official sources (knowledge/vienna_facts.json).

The agent calls lookup_facts instead of answering rule questions from memory,
so every rule it states comes with a source link and the date it was checked.
"""

import json
import re
import unicodedata
from pathlib import Path

FACTS_FILE = Path(__file__).resolve().parent.parent / "knowledge" / "vienna_facts.json"

TOPICS = [
    "meldezettel", "eu_registration", "residence_permit_renewal", "documents",
    "health_insurance", "tuition_fee", "deadlines", "tax", "orf_fee", "university",
]

# Extra search words per topic, so plain questions find the right facts.
SYNONYMS = {
    "meldezettel": ["register", "registration", "address", "anmelden", "wohnsitz", "move", "moving", "meldebestaetigung"],
    "eu_registration": ["anmeldebescheinigung", "eu", "eea", "ewr", "registration certificate"],
    "residence_permit_renewal": ["renew", "renewal", "permit", "aufenthaltsbewilligung", "verlaengerung", "ma 35", "ma35", "ects", "funds", "money"],
    "documents": ["photo", "passbild", "passfoto"],
    "health_insurance": ["insurance", "oegk", "versicherung", "e-card"],
    "tuition_fee": ["tuition", "studienbeitrag", "fee", "oeh", "semester"],
    "deadlines": ["deadline", "frist", "appeal", "einspruch", "beschwerde", "weekend", "holiday"],
    "tax": ["tax", "steuer", "finanzamt", "refund", "gutschrift", "arbeitnehmerveranlagung", "lohnsteuer", "finanzonline"],
    "orf_fee": ["orf", "gis", "obs", "haushaltsabgabe", "tv", "radio"],
    "university": ["university", "uni", "continuation", "fortsetzung", "semester", "enrolment", "u:space"],
}

_FACTS = None


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = text.replace("ß", "ss")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text


def load_facts():
    global _FACTS
    if _FACTS is None:
        _FACTS = json.loads(FACTS_FILE.read_text(encoding="utf-8"))["facts"]
    return _FACTS


def _applies(fact, citizenship=None, nationality=None):
    who = fact.get("applies_to", "everyone")
    if citizenship == "eu" and who == "non_eu":
        return False
    if citizenship == "non_eu" and who == "eu":
        return False
    if fact.get("nationality") and nationality and _norm(fact["nationality"]) != _norm(nationality):
        return False
    return True


def lookup_facts(topic=None, query=None, citizenship=None, nationality=None, limit=5):
    """Return the facts that best match a topic and/or a free-text question."""
    words = [w for w in re.findall(r"[a-z0-9]+", _norm(query)) if len(w) > 2]
    scored = []
    for fact in load_facts():
        if topic and fact["topic"] != topic:
            continue
        if not _applies(fact, citizenship, nationality):
            continue
        haystack = _norm(" ".join([fact["topic"], fact["fact"], fact.get("action", ""),
                                   " ".join(SYNONYMS.get(fact["topic"], []))]))
        score = sum(1 for w in words if w in haystack) if words else 1
        if fact.get("nationality") and nationality:
            score += 2
        if score:
            scored.append((score, fact))
    scored.sort(key=lambda item: -item[0])
    return [fact for _, fact in scored[:limit]]


def _unconfirmed(fact):
    return fact.get("confidence") == "check"


def format_fact(fact):
    """One short, sourced line for a chat reply. Unconfirmed facts are not stated as true."""
    line = fact["fact"]
    if fact.get("action"):
        line += " " + fact["action"]
    line = f"{line} (Source: {fact['sources'][0]}, checked {fact['checked_on']})"
    if _unconfirmed(fact):
        return "Unconfirmed, do not state this as true: " + line
    return line


def stale_facts(year):
    """Facts tied to one year that should be re-checked when that year is over."""
    return [f for f in load_facts() if re.fullmatch(r"\d{4}", f.get("valid_for", "")) and int(f["valid_for"]) < year]


TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "lookup_facts",
        "description": (
            "Look up verified Vienna rules (registration, EU registration certificate, residence permit "
            "renewal, health insurance, tuition fees, deadlines). Each fact has an official source link and "
            "a check date. Use this before stating any rule, amount or deadline, and quote the source."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "enum": TOPICS},
                "query": {"type": "string", "description": "The person's question in their words."},
            },
        },
    },
}


def run_tool(args, profile=None):
    """Tool entry point: filters by the person's citizenship and nationality from the profile."""
    args = args or {}
    profile = profile or {}
    facts = lookup_facts(
        topic=args.get("topic"),
        query=args.get("query"),
        citizenship=profile.get("citizenship"),
        nationality=profile.get("nationality"),
    )
    if not facts:
        return {"facts": [], "note": "No verified fact found. Say you are not sure and link https://www.oesterreich.gv.at."}
    confirmed = []
    unconfirmed = []
    for fact in facts:
        item = {
            "id": fact["id"],
            "fact": fact["fact"],
            "action": fact.get("action", ""),
            "consequence": fact.get("consequence", ""),
            "source": fact["sources"][0],
            "checked_on": fact["checked_on"],
            "valid_for": fact["valid_for"],
        }
        if _unconfirmed(fact):
            item["confirmed"] = False
            item["note"] = "Unconfirmed. Do not state this as true."
            unconfirmed.append(item)
        else:
            item["confirmed"] = True
            confirmed.append(item)
    return {"facts": confirmed, "unconfirmed": unconfirmed}
