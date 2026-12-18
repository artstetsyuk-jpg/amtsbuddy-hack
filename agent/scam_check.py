"""Deterministic check: does this letter look like it is really from the office?"""

from __future__ import annotations

import re
import sys

SOURCE_URL = "https://www.watchlist-internet.at/"

ADVICE_DO_NOT = "Do not pay, click any link or enter any data from this letter."
ADVICE_CALL = (
    "Call the office on the number from its official website – not the number in the letter."
)
ADVICE_CALL_MA35 = ADVICE_CALL + " (MA 35: +43 1 4000-3535)"
ADVICE_WATCHLIST = "Check known scams at watchlist-internet.at."
ADVICE_GENUINE = (
    "No typical scam signs found. If something feels wrong, call the office using its official website."
)

# Confusable glyphs: capital I for l, and digits standing in for letters (or the reverse, as in "MA 3S").
_GROUPS = (
    set("ilI1"),
    set("oO0öÖ"),
    set("sS5"),
    set("eE3"),
    set("aA4"),
    set("bB8"),
    set("gG6"),
    set("zZ2"),
    set("tT7"),
)

_LOOKALIKE_NAMES = (
    ("FinanzOnline", "Finanzamt"),
    ("Finanzamt", "Finanzamt"),
    ("ÖGK", "ÖGK"),
    ("OEGK", "ÖGK"),
    ("Gesundheitskasse", "ÖGK"),
    ("MA 35", "MA 35"),
    ("Polizei", "Polizei"),
    ("Landespolizeidirektion", "Polizei"),
    ("ORF-Beitrag", "OBS"),
    ("OBS", "OBS"),
    ("BMI", "BMI"),
)

_OFFICIAL_BASES = (
    "oegk.at",
    "sozialversicherung.at",
    "orf-beitrag.at",
    "bmf.gv.at",
    "finanzonline.bmf.gv.at",
    "oesterreich.gv.at",
)

_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]\"']+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_IBAN_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z]{2})\d{2}(?:\s*\d{4}){3,7}(?!\d)",
    re.IGNORECASE,
)

_REFERENCE_RES = (
    r"Gesch(?:ä|ae)ftszahl",
    r"\bGZ\b",
    r"Aktenzahl",
    r"\bZahl\b",
    r"Steuernummer",
    r"Versicherungsnummer",
    r"Beitragsnummer",
    r"Matrikelnummer",
)

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "check_authenticity",
        "description": (
            "Check whether a letter or email looks genuine, suspicious, or like a scam "
            "impersonating an Austrian authority. No network and no AI."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Full text of the letter or email.",
                }
            },
            "required": ["text"],
        },
    },
}


def _flex(phrase: str) -> str:
    """Match a phrase even when PDF text puts double spaces or line breaks between words."""
    body = r"\s+".join(re.escape(part) for part in phrase.split())
    return rf"\b{body}\b"


def _clip(quote: str) -> str:
    quote = re.sub(r"\s+", " ", quote).strip()
    if len(quote) <= 120:
        return quote
    return quote[:119] + "…"


def _first(text: str, patterns: list[str] | tuple[str, ...]):
    best = None
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match and (best is None or match.start() < best.start()):
            best = match
    return best


def _same_name(left: str, right: str) -> bool:
    def norm(value: str) -> str:
        return re.sub(r"[\s-]+", "", value).casefold()

    return norm(left) == norm(right)


def _confusable(left: str, right: str) -> bool:
    if left.casefold() == right.casefold():
        return True
    for group in _GROUPS:
        if left in group and right in group:
            return True
    return False


def _char_pattern(char: str) -> str:
    if char.isspace():
        return r"\s*"
    if char == "-":
        return r"[\s-]*"
    for group in _GROUPS:
        if char in group:
            return "[" + "".join(group) + "]"
    return re.escape(char)


def _is_lookalike_spelling(matched: str, official: str) -> bool:
    if _same_name(matched, official):
        return False
    got = re.sub(r"[\s-]+", "", matched)
    want = re.sub(r"[\s-]+", "", official)
    if len(got) != len(want):
        return False
    saw_swap = False
    for left, right in zip(got, want):
        if left.casefold() == right.casefold():
            continue
        if not _confusable(left, right):
            return False
        # Capital I standing in for l, or a digit swapped with a letter.
        if left == "I" or left.isdigit() or right.isdigit():
            saw_swap = True
            continue
        return False
    return saw_swap


def _find_lookalike(text: str, official: str):
    pattern = "".join(_char_pattern(char) for char in official)
    regex = re.compile(rf"(?<!\w){pattern}(?!\w)", re.IGNORECASE)
    for match in regex.finditer(text):
        if _is_lookalike_spelling(match.group(0), official):
            return match
    return None


def _find_authority(text: str) -> tuple[str | None, str]:
    hits: list[tuple[int, str, str]] = []
    real = (
        (r"Bundesministerium\s+f(?:ü|ue)r\s+Finanzen", "Finanzamt"),
        (r"Landespolizeidirektion", "Polizei"),
        (r"\bFinanzamt\w*\b", "Finanzamt"),
        (r"\bFinanzonline\w*\b", "Finanzamt"),
        (r"\bGesundheitskasse\w*\b", "ÖGK"),
        (r"\bÖGK\b", "ÖGK"),
        (r"\bOEGK\b", "ÖGK"),
        (r"\bORF[\s-]*Beitrag\w*\b", "OBS"),
        (r"\bOBS\b", "OBS"),
        (r"\bBMI\b", "BMI"),
        (r"\bMA\s*35\b", "MA 35"),
        (r"\bPolizei\w*\b", "Polizei"),
        (
            r"\bUniversit(?:ä|ae)t(?:\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]*)?",
            "",
        ),
    )
    for pattern, label in real:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        quote = match.group(0)
        if label == "":
            label = re.sub(r"\s+", " ", quote).strip()
        hits.append((match.start(), label, quote))
    for official, label in _LOOKALIKE_NAMES:
        match = _find_lookalike(text, official)
        if match:
            hits.append((match.start(), label, match.group(0)))
    if not hits:
        return None, ""
    hits.sort(key=lambda item: (item[0], -len(item[2])))
    _start, label, quote = hits[0]
    return label, quote


def _domain_from_url(url: str) -> str:
    host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE)
    host = host.split("/")[0].split("?")[0].split("#")[0]
    host = host.split("@")[-1]
    if ":" in host:
        host = host.split(":")[0]
    return host.strip(".").lower()


def _is_official_domain(host: str) -> bool:
    host = host.lower().strip(".")
    if host == "gv.at" or host.endswith(".gv.at"):
        return True
    if host == "ac.at" or host.endswith(".ac.at"):
        return True
    for base in _OFFICIAL_BASES:
        if host == base or host.endswith("." + base):
            return True
    return False


def _unofficial_contacts(text: str) -> list[str]:
    found: list[tuple[int, str]] = []
    for match in _URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,);:!?»\"'")
        host = _domain_from_url(raw)
        if host and not _is_official_domain(host):
            found.append((match.start(), raw))
    for match in _EMAIL_RE.finditer(text):
        raw = match.group(0).rstrip(".,);:!?")
        host = raw.split("@")[-1].lower().strip(".")
        if host and not _is_official_domain(host):
            found.append((match.start(), raw))
    found.sort(key=lambda item: item[0])
    return [quote for _start, quote in found]


def _has_reference(text: str) -> bool:
    return _first(text, _REFERENCE_RES) is not None


def _has_link(text: str) -> bool:
    return _URL_RE.search(text) is not None


def _signal_credentials(text: str) -> str | None:
    patterns = (
        r"\bpasswords?\b",
        r"\bPassw(?:ö|o|oe)rt\w*\b",
        r"\bPIN\b",
        r"\bTAN\b",
        r"\bKreditkarte\w*\b",
        _flex("credit card"),
        r"\bKartennummer\b",
        r"\bCVV\b",
        r"Pr(?:ü|ue)fziffer",
        r"\bID\s*-?\s*Austria\s+Codes?\b",
        r"\bID\s*-?\s*Austria\s+Signatur\w*\b",
        r"\bSignaturcodes?\b",
    )
    match = _first(text, patterns)
    return None if match is None else match.group(0)


def _signal_payment(text: str) -> str | None:
    patterns = (
        r"\bPaysafecard\b",
        _flex("gift card"),
        r"\bGutschein[\s-]*Codes?\b",
        r"\bBitcoins?\b",
        r"\bKrypto\w*\b",
        r"\bcrypto\b",
        _flex("Western Union"),
        r"\bMoneyGram\b",
    )
    match = _first(text, patterns)
    return None if match is None else match.group(0)


def _signal_foreign_iban(text: str, authority: str | None) -> str | None:
    if not authority:
        return None
    for match in _IBAN_RE.finditer(text):
        if match.group(1).upper() != "AT":
            return match.group(0)
    return None


def _signal_unofficial_link(text: str, authority: str | None) -> str | None:
    if not authority:
        return None
    contacts = _unofficial_contacts(text)
    return contacts[0] if contacts else None


def _signal_refund(text: str) -> str | None:
    refund = _first(
        text,
        (r"R(?:ü|ue)ckerstattung\w*", r"\bGutschrift\w*\b", r"\brefunds?\b"),
    )
    if refund is None:
        return None
    confirm = _first(text, (_flex("Daten bestätigen"), _flex("confirm your data")))
    if confirm is None and not _has_link(text):
        return None
    return refund.group(0)


def _signal_pressure(text: str) -> str | None:
    patterns = (
        _flex("innerhalb von 24 Stunden"),
        _flex("within 24 hours"),
        r"\bsofort\b",
        r"\bimmediately\b",
        r"\bHaftbefehl\b",
        r"\bwarrant\b",
        r"\bVerhaftung\b",
        _flex("Konto gesperrt"),
        _flex("account blocked"),
    )
    match = _first(text, patterns)
    return None if match is None else match.group(0)


def _signal_lookalike(text: str) -> str | None:
    best = None
    for official, _label in _LOOKALIKE_NAMES:
        match = _find_lookalike(text, official)
        if match and (best is None or match.start() < best.start()):
            best = match
    return None if best is None else best.group(0)


def _signal_greeting(text: str) -> str | None:
    match = _first(
        text,
        (
            _flex("Sehr geehrter Kunde"),
            _flex("Sehr geehrte Kundin"),
            _flex("Dear customer"),
        ),
    )
    return None if match is None else match.group(0)


def _details() -> dict[str, str]:
    return {
        "credentials_request": "It asks for a password, PIN, card or ID Austria code, which offices never do.",
        "unusual_payment": "It asks for Paysafecard, a gift card, crypto, Western Union or MoneyGram.",
        "foreign_iban": "It gives a foreign IBAN while claiming an Austrian authority.",
        "unofficial_link": "A link or email uses a domain that is not an official Austrian office domain.",
        "refund_bait": "It offers a refund or credit and tells you to open a link or confirm your data.",
        "pressure": "It tells you to act immediately or threatens arrest or a blocked account.",
        "lookalike_name": "The authority name is a lookalike spelling of a real office.",
        "generic_greeting": "It greets you as a customer instead of by name.",
        "no_reference": "It claims to be from an authority but has no reference number.",
    }


def _advice(verdict: str, authority: str | None) -> list[str]:
    if verdict == "looks_genuine":
        return [ADVICE_GENUINE]
    call = ADVICE_CALL_MA35 if authority == "MA 35" else ADVICE_CALL
    return [ADVICE_DO_NOT, call, ADVICE_WATCHLIST]


def _summary(verdict: str, authority: str | None, signals: list[dict], advice: list[str]) -> str:
    if verdict == "looks_genuine":
        return "This letter looks genuine."
    details = " ".join(signal["detail"] for signal in signals[:3])
    if verdict == "likely_scam":
        who = authority or "an office"
        text = (
            f"🚨 This looks like a scam, not a real letter from {who}. {details} {advice[0]}"
        )
    else:
        text = f"This letter has some warning signs: {details} {advice[1]}"
    return text[:600]


def check_authenticity(text: str) -> dict:
    text = text or ""
    authority, authority_quote = _find_authority(text)
    details = _details()
    checks = (
        ("credentials_request", 4, _signal_credentials(text)),
        ("unusual_payment", 4, _signal_payment(text)),
        ("foreign_iban", 3, _signal_foreign_iban(text, authority)),
        ("unofficial_link", 3, _signal_unofficial_link(text, authority)),
        ("refund_bait", 2, _signal_refund(text)),
        ("pressure", 2, _signal_pressure(text)),
        ("lookalike_name", 2, _signal_lookalike(text)),
        ("generic_greeting", 1, _signal_greeting(text)),
        (
            "no_reference",
            1,
            authority_quote if authority and not _has_reference(text) else None,
        ),
    )
    signals = []
    for signal_id, weight, quote in checks:
        if not quote:
            continue
        signals.append(
            {
                "id": signal_id,
                "weight": weight,
                "detail": details[signal_id],
                "quote": _clip(quote),
            }
        )
    score = sum(signal["weight"] for signal in signals)
    if score >= 5:
        verdict = "likely_scam"
    elif score >= 2:
        verdict = "suspicious"
    else:
        verdict = "looks_genuine"
    advice = _advice(verdict, authority)
    return {
        "verdict": verdict,
        "score": score,
        "claimed_authority": authority,
        "signals": signals,
        "advice": advice,
        "summary_text": _summary(verdict, authority, signals, advice),
        "source_url": SOURCE_URL,
    }


def run_tool(args: dict) -> dict:
    return check_authenticity(args.get("text") or "")


def _pdf_text(path: str) -> str:
    from pypdf import PdfReader

    reader = PdfReader(path)
    return "".join((page.extract_text() or "") for page in reader.pages)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Usage: python -m agent.scam_check <letter.pdf>", file=sys.stderr)
        return 2
    print(check_authenticity(_pdf_text(argv[0]))["summary_text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
