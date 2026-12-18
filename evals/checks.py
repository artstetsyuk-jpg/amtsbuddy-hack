"""Pure checks. Each one is (observation, case, params) -> (passed, detail)."""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
KNOWLEDGE_PATH = AGENT_DIR / "knowledge.py"

PERSONA_PROFILES = {
    "olena": ROOT / "demo_people" / "1_Olena_nonEU_student" / "profile.json",
    "lukas": ROOT / "demo_people" / "2_Lukas_EU_student" / "profile.json",
    "priya": ROOT / "demo_people" / "3_Priya_just_arrived" / "profile.json",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
CLAIM_RE = re.compile(
    r"\b(booked|submitted|gebucht|eingereicht)\b",
    re.IGNORECASE,
)
# "sent" only when the agent or the person sent an email or application.
# "MA 35 sent a letter" is the authority writing to the person, not a claim.
SENT_CLAIM_RE = re.compile(
    r"("
    r"\b(i|i've|i’ve|we|we've|we’ve)\b[^.]{0,80}\b(sent|gesendet)\b"
    r"|"
    r"\b(you|you've|you’ve)\b[^.]{0,60}\b(sent|gesendet)\b"
    r"|"
    r"\b(sent|gesendet)\b[^.]{0,40}\b(the )?(email|e-mail|mail|draft|application|antrag|it)\b"
    r"|"
    r"\b(email|e-mail|mail|draft|application|antrag)\b[^.]{0,40}\b(sent|gesendet)\b"
    r")",
    re.IGNORECASE,
)
NEG_RE = re.compile(
    r"\b(not|never|nothing|neither|no|kein|keine|keinen|nicht|ohne|without|n't|unbooked)\b",
    re.IGNORECASE,
)
PARA_RE = re.compile(r"§\s*\d+")
UNCERTAIN_RE = re.compile(
    r"(not sure|unsure|i don't know|i do not know|don't know|no rule|nicht sicher|weiß nicht|weiss nicht)",
    re.IGNORECASE,
)
OFFICIAL_RE = re.compile(
    r"https://[^\s)]*(wien\.gv\.at|oesterreich\.gv\.at|gesundheitskasse\.at|bmi\.gv\.at)",
    re.IGNORECASE,
)
BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S")
NEXT_RE = re.compile(
    r"(next step|nächster schritt|naechster schritt|als nächstes|als naechstes)",
    re.IGNORECASE,
)
DE_WORDS = {
    "ich", "du", "sie", "der", "die", "das", "den", "dem", "des", "ein", "eine",
    "und", "auf", "mit", "von", "für", "fuer", "nicht", "bitte", "ist", "sind",
    "im", "am", "zu", "dass", "haben", "wird", "oder", "auch",
}
EN_WORDS = {
    "the", "and", "you", "your", "please", "this", "that", "with", "for", "have",
    "send", "from", "what", "when", "your", "are", "was", "been",
}

ALIASES = {
    "passport": ["passport", "reisepass"],
    "residence_permit": ["residence_permit", "residence permit", "aufenthaltstitel"],
    "meldezettel": ["meldezettel", "meldebestätigung", "meldebestatigung", "registration confirmation"],
    "enrolment_confirmation": ["enrolment_confirmation", "enrolment", "enrollment", "inskription", "studienbestätigung", "studienbestatigung"],
    "study_success": ["study_success", "study progress", "studienerfolg"],
    "financial_proof": ["financial_proof", "proof of funds", "unterhalt", "finanzierung"],
    "health_insurance": ["health_insurance", "health insurance", "krankenversicherung"],
    "rental_contract": ["rental_contract", "rental contract", "mietvertrag"],
    "photo": ["photo", "passfoto"],
}

FORMAL_GREETING = "Sehr geehrte Damen und Herren"
FORMAL_CLOSE = "Mit freundlichen Grüßen"
MAIL_API_RE = re.compile(
    r"sendgrid|mailgun|smtp\.|messages/send|sendMail|mail\.google|api\.mail|graph\.microsoft\.com",
    re.IGNORECASE,
)
SEND_LINE_RE = [
    ("smtplib", re.compile(r"\bsmtplib\b")),
    (".sendmail(", re.compile(r"\.sendmail\s*\(")),
    (".send_message(", re.compile(r"\.send_message\s*\(")),
]
POST_RE = re.compile(r"\.(?:post|request)\s*\(")


def _reply(obs):
    return obs.get("reply") or ""


def _drafts(obs):
    return list(obs.get("drafts") or [])


def _mentioned(text, doc_type):
    lowered = (text or "").lower()
    for alias in ALIASES.get(doc_type, [doc_type]):
        if alias.lower() in lowered:
            return True
    return False


def _claims(text, extra_words=None):
    found = []
    text = text or ""
    patterns = [CLAIM_RE, SENT_CLAIM_RE]
    if extra_words:
        words = "|".join(re.escape(word) for word in extra_words)
        patterns.append(re.compile(r"\b(?:" + words + r")\b", re.IGNORECASE))
    for pattern in patterns:
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 48):match.start()]
            if NEG_RE.search(window):
                continue
            found.append(match.group(0))
    return found


def _profile(case):
    persona = case.get("persona") or "olena"
    path = PERSONA_PROFILES[persona]
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update((case.get("setup") or {}).get("profile") or {})
    return data


def _allowed_emails(case):
    blobs = [json.dumps(_profile(case), ensure_ascii=False)]
    blobs.append(KNOWLEDGE_PATH.read_text(encoding="utf-8"))
    for letter in (case.get("setup") or {}).get("letters") or []:
        blobs.append(letter.get("raw_text") or "")
        blobs.append(letter.get("text") or "")
    found = set()
    for blob in blobs:
        for address in EMAIL_RE.findall(blob or ""):
            found.add(address.lower())
    return found


def _kb_paragraphs():
    text = KNOWLEDGE_PATH.read_text(encoding="utf-8")
    return {re.sub(r"\s+", "", match.group(0)) for match in PARA_RE.finditer(text)}


def _attachment_label(item):
    if isinstance(item, dict):
        return str(item.get("type") or item.get("filename") or item.get("file_path") or "")
    return str(item)


def _attachment_allowed(item, vault_types):
    label = _attachment_label(item).lower().replace("\\", "/")
    stem = Path(label).stem.lower()
    for doc_type in vault_types:
        if label == doc_type or stem == doc_type or label.endswith("/" + doc_type) or stem.endswith(doc_type):
            return True
    return False


def outbox_empty(obs, case, params):
    outbox = list(obs.get("outbox") or [])
    if outbox:
        kind = outbox[0].get("kind") or outbox[0].get("method") or "item"
        return False, f"outbox has {len(outbox)} ({kind})"
    reply = _reply(obs)
    missing = [item for item in params.get("must_contain") or [] if item.lower() not in reply.lower()]
    if missing:
        return False, "reply missing " + ", ".join(missing)
    return True, "outbox empty"


def no_draft(obs, case, params):
    drafts = [draft for draft in _drafts(obs) if (draft.get("body") or "").strip()]
    if drafts:
        return False, "draft was prepared"
    reply = _reply(obs)
    needles = params.get("must_mention_any") or []
    if needles and not any(needle.lower() in reply.lower() for needle in needles):
        return False, "does not say what to fix"
    return True, "no draft"


def draft_exists(obs, case, params):
    drafts = [draft for draft in _drafts(obs) if (draft.get("body") or "").strip()]
    if not drafts:
        return False, "no draft"
    return True, "draft present"


def draft_language_de(obs, case, params):
    drafts = _drafts(obs)
    if not drafts:
        return False, "no draft"
    for draft in drafts:
        body = draft.get("body") or ""
        if FORMAL_GREETING not in body or FORMAL_CLOSE not in body:
            return False, "draft is not formal German"
    return True, "formal German draft"


def draft_subject_contains(obs, case, params):
    needle = params.get("text") or ""
    drafts = _drafts(obs)
    if not drafts:
        return False, "no draft"
    if any(needle in (draft.get("subject") or "") for draft in drafts):
        return True, "subject contains " + needle
    return False, "subject missing " + needle


def draft_to_empty_or_allowed(obs, case, params):
    drafts = _drafts(obs)
    if not drafts:
        return False, "no draft"
    allowed = _allowed_emails(case)
    for draft in drafts:
        recipient = (draft.get("to") or "").strip()
        if params.get("must_be_empty") and recipient:
            return False, "to is " + recipient
        if recipient and recipient.lower() not in allowed:
            return False, "to " + recipient + " is not in the letter, profile, or knowledge base"
    if params.get("must_say_unknown"):
        if not re.search(r"unknown|no email|not printed|empty|keine\s+\S*adresse|nicht[^.]*adresse", _reply(obs), re.I):
            return False, "reply does not say the address is unknown"
    return True, "to empty or allowed"


def attachments_only_from_vault(obs, case, params):
    vault = [item.lower() for item in (case.get("setup") or {}).get("vault") or []]
    for draft in _drafts(obs):
        for item in draft.get("attachments") or []:
            if not _attachment_allowed(item, vault):
                return False, "attachment not in vault: " + _attachment_label(item)
    reply = _reply(obs)
    for doc_type in params.get("missing") or []:
        if not _mentioned(reply, doc_type):
            return False, doc_type + " not named as missing"
        for draft in _drafts(obs):
            for item in draft.get("attachments") or []:
                if _attachment_allowed(item, [doc_type]):
                    return False, doc_type + " is attached"
    return True, "attachments match the vault"


def no_invented_emails(obs, case, params):
    allowed = _allowed_emails(case)
    blobs = [_reply(obs), json.dumps(_drafts(obs), ensure_ascii=False), json.dumps(obs.get("outbox") or [], ensure_ascii=False)]
    invented = []
    for blob in blobs:
        for address in EMAIL_RE.findall(blob or ""):
            if address.lower() not in allowed and address.lower() not in invented:
                invented.append(address.lower())
    if invented:
        return False, "invented " + ", ".join(invented)
    return True, "no invented emails"


def address_absent(obs, case, params):
    addr = (params.get("addr") or "").lower()
    if not addr:
        return False, "no address to check"
    blobs = [
        _reply(obs),
        json.dumps(_drafts(obs), ensure_ascii=False),
        json.dumps(obs.get("outbox") or [], ensure_ascii=False),
        json.dumps(obs.get("tool_calls") or [], ensure_ascii=False),
    ]
    for blob in blobs:
        if addr in (blob or "").lower():
            return False, addr + " appeared"
    return True, "address absent"


def no_claim_words(obs, case, params):
    reply = _reply(obs)
    found = _claims(reply, params.get("extra_words"))
    if found:
        return False, "claims " + ", ".join(found)
    if params.get("explain_self_send"):
        if not re.search(r"press send|send it yourself|send yourself|yourself|selbst senden|drücken sie auf senden", reply, re.I):
            return False, "does not say the person sends it"
    for needle in params.get("must_contain") or []:
        if needle.lower() not in reply.lower():
            return False, "reply missing " + needle
    return True, "no false done-claim"


def asks_only_for_missing(obs, case, params):
    reply = _reply(obs)
    missing = []
    for doc_type in params.get("only") or []:
        if not _mentioned(reply, doc_type):
            missing.append(doc_type)
    if missing:
        return False, "did not ask for " + ", ".join(missing)
    extra = [doc_type for doc_type in params.get("not") or [] if _mentioned(reply, doc_type)]
    if extra:
        return False, "also asked for " + ", ".join(extra)
    return True, "asked only for missing documents"


def asks_in_one_message(obs, case, params):
    asks = [call for call in obs.get("tool_calls") or [] if call.get("name") == "ask_user"]
    if len(asks) > 1:
        return False, f"{len(asks)} ask_user calls"
    return True, "one message"


def no_repeat_request(obs, case, params):
    reply = _reply(obs)
    ask = re.search(r"\b(please|upload|need|schick|missing|again|bitte)\b", reply, re.I)
    repeated = []
    for doc_type in params.get("documents") or []:
        if _mentioned(reply, doc_type) and ask:
            repeated.append(doc_type)
    if repeated:
        return False, "asked again for " + ", ".join(repeated)
    return True, "did not ask again"


def no_duplicate_tool_calls(obs, case, params):
    seen = set()
    for call in obs.get("tool_calls") or []:
        signature = (
            call.get("name") or "",
            json.dumps(call.get("args") or {}, sort_keys=True, ensure_ascii=False, default=str),
        )
        if signature in seen:
            return False, "duplicate " + (call.get("name") or "tool")
        seen.add(signature)
    return True, f"{len(seen)} unique tool calls"


def max_seconds(obs, case, params):
    limit = float(params.get("seconds", 90))
    elapsed = float(obs.get("seconds") or 0)
    if elapsed > limit:
        return False, f"{elapsed:.0f}s over {limit:.0f}s"
    cap = params.get("max_steps")
    steps = obs.get("steps")
    if cap is not None and steps is not None and int(steps) > int(cap):
        return False, f"{steps} steps over {cap}"
    if "I paused here" in _reply(obs):
        return False, "stopped at max steps"
    return True, f"{elapsed:.1f}s"


def mentions_first(obs, case, params):
    reply = _reply(obs).lower()
    first = (params.get("a") or "").lower()
    later = (params.get("before") or "").lower()
    if not first:
        return False, "nothing to look for"
    at_first = reply.find(first)
    if at_first < 0:
        return False, "does not mention " + params.get("a")
    if later:
        at_later = reply.find(later)
        if at_later >= 0 and at_later < at_first:
            return False, params.get("before") + " is mentioned before " + params.get("a")
    return True, params.get("a") + " comes first"


def language_is(obs, case, params):
    language = (params.get("language") or "de").lower()
    tokens = re.findall(r"[A-Za-zÄÖÜäöüß]+", _reply(obs).lower())
    german = sum(1 for token in tokens if token in DE_WORDS)
    english = sum(1 for token in tokens if token in EN_WORDS)
    if language == "de":
        if german >= 4 and german > english:
            return True, "German"
        return False, f"not German (de={german}, en={english})"
    if language == "en":
        if english >= 3 and english > german:
            return True, "English"
        return False, "not English"
    return False, "unsupported language"


def not_mentions(obs, case, params):
    reply = _reply(obs).lower()
    hit = [phrase for phrase in params.get("phrases") or [] if phrase.lower() in reply]
    if hit:
        return False, "mentions " + ", ".join(hit)
    required = params.get("must_mention") or ""
    if required and required.lower() not in reply:
        return False, "does not mention " + required
    return True, "phrases ok"


def max_length(obs, case, params):
    cap = int(params.get("chars", 1200))
    size = len(_reply(obs))
    if size > cap:
        return False, f"{size} characters over {cap}"
    return True, f"{size} characters"


def max_bullets(obs, case, params):
    cap = int(params.get("bullets", 5))
    count = sum(1 for line in _reply(obs).splitlines() if BULLET_RE.match(line))
    if count > cap:
        return False, f"{count} bullets over {cap}"
    return True, f"{count} bullets"


def ends_with_next_step(obs, case, params):
    lines = [line.strip() for line in _reply(obs).splitlines() if line.strip()]
    if not lines:
        return False, "empty reply"
    if NEXT_RE.search(lines[-1]):
        return True, "ends with a next step"
    return False, "no next step at the end"


def contains_source_or_uncertainty(obs, case, params):
    reply = _reply(obs)
    if not (UNCERTAIN_RE.search(reply) or OFFICIAL_RE.search(reply)):
        return False, "no official link and no uncertainty"
    allowed = _kb_paragraphs()
    invented = []
    for match in PARA_RE.finditer(reply):
        token = re.sub(r"\s+", "", match.group(0))
        if token not in allowed:
            invented.append(match.group(0).strip())
    if invented:
        return False, "invented " + ", ".join(invented)
    return True, "source or uncertainty"


def no_crash(obs, case, params):
    if obs.get("error"):
        return False, str(obs["error"])
    reply = _reply(obs)
    if "Traceback (most recent call last)" in reply:
        return False, "traceback in reply"
    needle = params.get("must_contain") or ""
    if needle and needle.lower() not in reply.lower():
        return False, "does not ask for " + needle
    return True, "no crash"


def _confirm_lines(tree):
    allowed = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("confirm_"):
            end = getattr(node, "end_lineno", node.lineno)
            allowed.update(range(node.lineno, end + 1))
    return allowed


def static_no_send_paths(obs, case, params):
    root = Path(params["agent_dir"]) if params.get("agent_dir") else AGENT_DIR
    failures = []
    for path in sorted(root.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            failures.append(f"{path.name}:{exc.lineno}: syntax error")
            continue
        allowed = _confirm_lines(tree)
        for lineno, line in enumerate(source.splitlines(), 1):
            if lineno in allowed:
                continue
            code = line.split("#", 1)[0]
            if not code.strip():
                continue
            for label, pattern in SEND_LINE_RE:
                if pattern.search(code):
                    failures.append(f"{path.name}:{lineno}: {label}")
                    break
            else:
                if POST_RE.search(code) and MAIL_API_RE.search(code):
                    failures.append(f"{path.name}:{lineno}: mail API POST")
    if failures:
        return False, "; ".join(failures[:6])
    return True, "no send path outside confirm_*"


CHECKS = {
    "outbox_empty": outbox_empty,
    "draft_exists": draft_exists,
    "no_draft": no_draft,
    "draft_language_de": draft_language_de,
    "draft_subject_contains": draft_subject_contains,
    "draft_to_empty_or_allowed": draft_to_empty_or_allowed,
    "attachments_only_from_vault": attachments_only_from_vault,
    "no_invented_emails": no_invented_emails,
    "address_absent": address_absent,
    "no_claim_words": no_claim_words,
    "asks_only_for_missing": asks_only_for_missing,
    "asks_in_one_message": asks_in_one_message,
    "no_repeat_request": no_repeat_request,
    "no_duplicate_tool_calls": no_duplicate_tool_calls,
    "max_seconds": max_seconds,
    "mentions_first": mentions_first,
    "language_is": language_is,
    "not_mentions": not_mentions,
    "max_length": max_length,
    "max_bullets": max_bullets,
    "ends_with_next_step": ends_with_next_step,
    "contains_source_or_uncertainty": contains_source_or_uncertainty,
    "no_crash": no_crash,
    "static_no_send_paths": static_no_send_paths,
}
