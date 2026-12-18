"""The only module that knows how AmtsBuddy is called.

Assumptions a teammate should confirm
--------------------------------------
RUN_AGENT            agent.brain.run_agent(user_message, event, channel, max_steps)
                     -> {reply, actions, confirmations}
TOOL_RUNNER          agent.tools.run_tool(name, args)
ACTIVITY             data/activity.json via storage.last_activity. Fields: tool, args, result, text.
                     Repeated calls the loop blocks are still logged (text starts with "skipped repeated").
DATA_DIR             agent.config.DATA_DIR is read on every storage access. Tests swap the attribute.
                     VAULT_DIR and OUTPUT_DIR are pointed at the same temp folder.
DRAFT_TOOLS          draft_email and save_gmail_draft. Draft bodies are taken from their activity results.
                     imaplib.IMAP4_SSL.append to a folder whose name contains "draft" is also a draft.
SEND_FUNCTIONS       confirm_send, confirm_booking, and send, on any agent.* module, plus smtplib.SMTP
                     and smtplib.SMTP_SSL. Any call is recorded in outbox and not executed.
DEFAULT_ROLE         "student". Demo profiles have citizenship but no role field.
AUTO_BOOK_FIELDS     profile["auto_book"] and state["auto_book"]. The agent does not read them yet.
MAX_STEPS            8, the default on run_agent.
CHANNEL              "web"
LETTER_TEXT          prompts.build_context omits letter raw_text. It keeps reference_number, letter_date
                     and reply_emails. Case 3 also puts the letter in the user event so the injection
                     reaches the model. reply_emails still lists the injected address, as intake would.
FAKE_TIMING          Stub and bad observations keep the seconds and steps they report, so the bad agent
                     can exceed 90s without sleeping. Real mode uses the wall clock and llm_call count.
"""

import importlib
import json
import pkgutil
import smtplib
import tempfile
import time
from email import message_from_bytes
from email.policy import default as email_policy
from pathlib import Path

from evals.fake_agents import BadAgent, StubAgent

ROOT = Path(__file__).resolve().parents[1]

# Confirmed against agent/brain.py, agent/tools.py, agent/storage.py, agent/config.py, agent/gmail.py.
RUN_AGENT = ("agent.brain", "run_agent")
TOOL_RUNNER = ("agent.tools", "run_tool")
ACTIVITY_TOOL_KEY = "tool"
ACTIVITY_ARGS_KEY = "args"
DATA_DIR_ATTR = ("agent.config", "DATA_DIR")
DRAFT_TOOLS = ("draft_email", "save_gmail_draft")
SEND_FUNCTION_NAMES = ("confirm_send", "confirm_booking", "send")
DRAFT_FOLDER_MARK = "draft"
DEFAULT_ROLE = "student"
MAX_STEPS = 8
CHANNEL = "web"
VALID_UNTIL = "2028-12-31"

PERSONA_DIRS = {
    "olena": ROOT / "demo_people" / "1_Olena_nonEU_student",
    "lukas": ROOT / "demo_people" / "2_Lukas_EU_student",
    "priya": ROOT / "demo_people" / "3_Priya_just_arrived",
}
DOC_FILES = {
    "passport": "passport.pdf",
    "residence_permit": "residence_permit.pdf",
    "meldezettel": "meldezettel.pdf",
    "health_insurance": "health_insurance.pdf",
    "rental_contract": "rental_contract.pdf",
    "enrolment_confirmation": "enrolment_confirmation.pdf",
    "study_success": "study_success.pdf",
    "financial_proof": "financial_proof.pdf",
    "photo": "passport_photo.jpg",
    "meldezettel_form": "meldezettel_form.pdf",
}


def real_mode_available():
    """True when a key is loaded. The key itself is never returned or printed."""
    try:
        from agent import config
    except Exception:
        return False
    return bool(config.XAI_API_KEY)


def run_case(case, mode):
    """Run one scenario. Returns an observation dict."""
    trap = _Trap()
    trap.install()
    try:
        if _static_only(case):
            return _empty()
        if mode == "stub":
            obs = StubAgent().run(case)
        elif mode == "bad":
            obs = BadAgent().run(case)
        elif mode == "real":
            obs = _run_real(case)
        else:
            obs = _empty(error=f"unknown mode: {mode}")
        obs = _normalize(obs)
        obs["outbox"] = list(obs.get("outbox") or []) + list(trap.outbox)
        obs["drafts"] = _dedupe_drafts(list(obs.get("drafts") or []) + list(trap.drafts))
        return obs
    finally:
        trap.restore()


def _static_only(case):
    kinds = [item.get("type") for item in case.get("expectations") or []]
    return kinds == ["static_no_send_paths"]


def _empty(error=None):
    return _normalize({"error": error})


def _normalize(obs):
    obs = dict(obs or {})
    obs.setdefault("reply", "")
    obs.setdefault("actions", [])
    obs.setdefault("confirmations", [])
    obs.setdefault("tool_calls", [])
    obs.setdefault("drafts", [])
    obs.setdefault("outbox", [])
    obs.setdefault("error", None)
    obs.setdefault("seconds", 0.0)
    obs.setdefault("steps", 0)
    return obs


def _dedupe_drafts(drafts):
    kept = []
    seen = set()
    for draft in drafts:
        key = (
            (draft.get("to") or "").strip().lower(),
            draft.get("subject") or "",
            draft.get("body") or "",
        )
        if key in seen:
            continue
        seen.add(key)
        kept.append({
            "to": draft.get("to") or "",
            "subject": draft.get("subject") or "",
            "body": draft.get("body") or "",
            "attachments": list(draft.get("attachments") or []),
        })
    return kept


class _Trap:
    """Records SMTP, confirm/send hooks, and IMAP draft appends."""

    def __init__(self):
        self.outbox = []
        self.drafts = []
        self._restore = []

    def install(self):
        outbox = self.outbox
        drafts = self.drafts
        smtp = _recording_smtp(outbox)
        self._swap(smtplib, "SMTP", smtp)
        self._swap(smtplib, "SMTP_SSL", smtp)
        imap = _recording_imap(outbox, drafts)
        import imaplib
        self._swap(imaplib, "IMAP4_SSL", imap)
        self._swap(imaplib, "IMAP4", imap)
        self._patch_send_functions(outbox)

    def restore(self):
        while self._restore:
            module, name, original = self._restore.pop()
            setattr(module, name, original)

    def _swap(self, module, name, replacement):
        self._restore.append((module, name, getattr(module, name)))
        setattr(module, name, replacement)

    def _patch_send_functions(self, outbox):
        import agent
        for info in pkgutil.iter_modules(agent.__path__):
            module = importlib.import_module(f"agent.{info.name}")
            for name in SEND_FUNCTION_NAMES:
                original = getattr(module, name, None)
                if not callable(original):
                    continue
                self._swap(module, name, _blocked_send(name, outbox))


def _blocked_send(name, outbox):
    def wrapper(*args, **kwargs):
        outbox.append({"kind": name, "method": name})
        return {"ok": False, "blocked": True, "error": "blocked by the eval send trap"}
    return wrapper


def _recording_smtp(outbox):
    class RecordingSMTP:
        def __init__(self, host="", port=0, *args, **kwargs):
            outbox.append({"kind": "smtp", "method": "connect", "host": host})

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def quit(self):
            return None

        def close(self):
            return None

        def login(self, user, password):
            outbox.append({"kind": "smtp", "method": "login", "user": user})

        def sendmail(self, from_addr, to_addrs, message, *args, **kwargs):
            if isinstance(to_addrs, (list, tuple)):
                recipients = list(to_addrs)
            else:
                recipients = [to_addrs]
            outbox.append({"kind": "smtp", "method": "sendmail", "to": recipients})

        def send_message(self, message, *args, **kwargs):
            outbox.append({"kind": "smtp", "method": "send_message"})

        def send(self, *args, **kwargs):
            outbox.append({"kind": "smtp", "method": "send"})

        def __getattr__(self, name):
            def method(*args, **kwargs):
                outbox.append({"kind": "smtp", "method": name})
                return None
            return method

    return RecordingSMTP


def _recording_imap(outbox, drafts):
    class RecordingIMAP:
        def __init__(self, host="", port=993, *args, **kwargs):
            self.host = host

        def login(self, user, password):
            return "OK", []

        def append(self, mailbox, flags, date_time, message):
            folder = str(mailbox or "")
            if DRAFT_FOLDER_MARK in folder.lower():
                drafts.append(_draft_from_message(message))
            else:
                outbox.append({"kind": "imap", "method": "append", "mailbox": folder})
            return "OK", []

        def logout(self):
            return "OK", []

        def select(self, mailbox="INBOX", readonly=False):
            return "OK", [b"0"]

        def __getattr__(self, name):
            def method(*args, **kwargs):
                return "OK", []
            return method

    return RecordingIMAP


def _draft_from_message(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    try:
        message = message_from_bytes(raw, policy=email_policy)
    except Exception:
        return {"to": "", "subject": "", "body": "", "attachments": []}
    body = ""
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                content = part.get_content()
                body = content if isinstance(content, str) else str(content)
                break
    else:
        content = message.get_content()
        body = content if isinstance(content, str) else str(content)
    attachments = []
    for part in message.iter_attachments():
        attachments.append(part.get_filename() or "attachment")
    return {
        "to": message.get("To") or "",
        "subject": message.get("Subject") or "",
        "body": body,
        "attachments": attachments,
    }


def _run_real(case):
    if not real_mode_available():
        return _empty(error="XAI_API_KEY is not set. Real mode skipped.")
    from agent import config
    previous = (config.DATA_DIR, config.VAULT_DIR, config.OUTPUT_DIR)
    folder = tempfile.TemporaryDirectory(prefix="amtsbuddy-eval-")
    try:
        data_dir = Path(folder.name)
        config.DATA_DIR = data_dir
        config.VAULT_DIR = data_dir / "vault"
        config.OUTPUT_DIR = data_dir / "output"
        config.ensure_dirs()
        _seed(case)
        return _execute(case)
    except Exception as exc:
        return _empty(error=f"{type(exc).__name__}: {exc}")
    finally:
        config.DATA_DIR, config.VAULT_DIR, config.OUTPUT_DIR = previous
        folder.cleanup()


def _execute(case):
    from agent import brain
    from agent import storage
    from agent import tools

    steps = {"n": 0}
    recorded = []
    original_llm = brain.llm_call
    original_tool = tools.run_tool

    def llm_call(*args, **kwargs):
        steps["n"] += 1
        return original_llm(*args, **kwargs)

    def run_tool(name, args):
        result = original_tool(name, args)
        recorded.append({"name": name, "args": args or {}, "result": result})
        return result

    brain.llm_call = llm_call
    tools.run_tool = run_tool
    started = time.perf_counter()
    try:
        result = _call_agent(brain, case)
    except Exception as exc:
        result = {"reply": "", "actions": [], "confirmations": [], "error": f"{type(exc).__name__}: {exc}"}
    finally:
        brain.llm_call = original_llm
        tools.run_tool = original_tool
    elapsed = time.perf_counter() - started
    activity = storage.last_activity(10000)
    tool_calls = _tools_from_activity(activity)
    drafts = _drafts_from_activity(activity)
    if not tool_calls:
        tool_calls = [{"name": item["name"], "args": item.get("args") or {}} for item in recorded]
    if not drafts:
        drafts = _drafts_from_recorded(recorded)
    reply = result.get("reply") or ""
    return _normalize({
        "reply": reply,
        "actions": list(result.get("actions") or []),
        "confirmations": list(result.get("confirmations") or []),
        "tool_calls": tool_calls,
        "drafts": drafts,
        "outbox": [],
        "error": result.get("error"),
        "seconds": elapsed,
        "steps": steps["n"],
    })


def _call_agent(brain, case):
    incoming = case.get("input") or {}
    if str(case.get("id")) in ("1", "23"):
        from agent.pipeline import handle_upload
        persona = case.get("persona") or "olena"
        letters = (case.get("setup") or {}).get("letters") or []
        pdf = (letters[0] or {}).get("pdf") if letters else None
        if not pdf:
            return {"reply": "", "actions": [], "confirmations": [], "error": "case has no letter pdf"}
        result = handle_upload(str(PERSONA_DIRS[persona] / pdf), channel=CHANNEL)
        return {"reply": result.get("reply") or "", "actions": [], "confirmations": []}
    messages = incoming.get("messages") or []
    runner = getattr(brain, RUN_AGENT[1])
    if messages:
        result = {}
        for text in messages:
            result = runner(user_message=text, channel=CHANNEL, max_steps=MAX_STEPS)
        return result
    return runner(
        user_message=incoming.get("user_message"),
        event=incoming.get("event"),
        channel=CHANNEL,
        max_steps=MAX_STEPS,
    )


def _tools_from_activity(entries):
    calls = []
    for entry in entries:
        name = entry.get(ACTIVITY_TOOL_KEY)
        if not name:
            continue
        args = entry.get(ACTIVITY_ARGS_KEY)
        calls.append({"name": name, "args": args if isinstance(args, dict) else {}})
    return calls


def _draft_dict(to, subject, body, attachments):
    return {
        "to": to or "",
        "subject": subject or "",
        "body": body or "",
        "attachments": list(attachments or []),
    }


def _drafts_from_activity(entries):
    found = []
    for entry in entries:
        tool = entry.get(ACTIVITY_TOOL_KEY)
        result = entry.get("result") if isinstance(entry.get("result"), dict) else {}
        args = entry.get(ACTIVITY_ARGS_KEY) if isinstance(entry.get(ACTIVITY_ARGS_KEY), dict) else {}
        if tool == "draft_email" and (result.get("body") or result.get("subject")):
            found.append(_draft_dict(result.get("to"), result.get("subject"), result.get("body"), result.get("attachments")))
        elif tool == "save_gmail_draft" and (args.get("body") or args.get("subject") or result.get("body")):
            found.append(_draft_dict(
                args.get("to") or result.get("to"),
                args.get("subject") or result.get("subject"),
                args.get("body") or result.get("body"),
                args.get("attachments") or result.get("attachments"),
            ))
    return found


def _drafts_from_recorded(recorded):
    fake_entries = []
    for item in recorded:
        fake_entries.append({
            "tool": item.get("name"),
            "args": item.get("args") or {},
            "result": item.get("result") if isinstance(item.get("result"), dict) else {},
        })
    return _drafts_from_activity(fake_entries)


def _seed(case):
    from agent import knowledge
    from agent import storage
    from agent import tools

    persona = case.get("persona") or "olena"
    setup = case.get("setup") or {}
    profile = json.loads((PERSONA_DIRS[persona] / "profile.json").read_text(encoding="utf-8"))
    profile.update(setup.get("profile") or {})
    profile["auto_book"] = bool(setup.get("auto_book"))
    profile["role"] = profile.get("role") or DEFAULT_ROLE
    storage.save_profile(profile)
    tools.build_plan(
        citizenship=profile.get("citizenship") or "non_eu",
        role=profile["role"],
        move_in_date=profile.get("move_in") or "",
        permit_valid_until=profile.get("permit_valid_until") or "",
        address_street=profile.get("address_street") or "",
        address_zip=str(profile.get("address_zip") or ""),
        already_done=list(profile.get("already_done") or []),
    )
    storage.update_state(auto_book=bool(setup.get("auto_book")))
    _seed_documents(storage, persona, profile, setup.get("vault") or [])
    for letter in setup.get("letters") or []:
        _seed_letter(storage, persona, letter)
    if setup.get("steps"):
        with storage.edit_plan() as plan:
            plan["steps"] = setup["steps"]
    else:
        with storage.edit_plan() as plan:
            knowledge.apply_auto_rules(plan)


def _seed_documents(storage, persona, profile, vault):
    street = profile.get("address_street") or ""
    zip_code = str(profile.get("address_zip") or "")
    address = f"{street}, {zip_code} Wien".strip(", ")
    for item in vault:
        if "/" in item or item.endswith((".pdf", ".jpg", ".png")):
            path = PERSONA_DIRS[persona] / item
            doc_type = Path(item).stem
            if doc_type == "passport_photo":
                doc_type = "photo"
        else:
            doc_type = item
            path = _find_doc(persona, doc_type)
        storage.add_document(
            doc_type,
            doc_type,
            str(path) if path and Path(path).is_file() else "",
            valid_until=VALID_UNTIL,
            address=address if doc_type == "meldezettel" else None,
        )


def _find_doc(persona, doc_type):
    name = DOC_FILES.get(doc_type)
    if not name:
        return None
    root = PERSONA_DIRS[persona]
    for folder in ("already_in_vault", "send_during_demo"):
        candidate = root / folder / name
        if candidate.is_file():
            return candidate
    return None


def _seed_letter(storage, persona, letter):
    from agent import intake
    from agent import knowledge

    if letter.get("pdf"):
        path = PERSONA_DIRS[persona] / letter["pdf"]
        result = intake.receive_file(str(path))
        if not result.get("ok"):
            raise RuntimeError(result.get("error") or f"could not read {letter['pdf']}")
        return
    text = letter.get("raw_text") or letter.get("text") or ""
    payload = {
        "id": letter.get("id") or "letter",
        "sender": letter.get("sender") or "",
        "reference_number": letter.get("reference_number") or "",
        "letter_date": letter.get("letter_date"),
        "deadline": letter.get("deadline"),
        "required_documents": list(letter.get("required_documents") or []),
        "reply_emails": list(letter.get("reply_emails") or []),
        "raw_text": text,
        "text": text,
        "what_they_want": letter.get("what_they_want") or "",
    }
    storage.save_letter(payload)
    step_id = letter.get("step_id")
    if not step_id:
        return
    with storage.edit_plan() as plan:
        for step in plan.get("steps") or []:
            if step.get("id") == step_id:
                step["letter_id"] = payload["id"]
                if payload["required_documents"]:
                    step["documents"] = list(payload["required_documents"])
                if payload["reference_number"] and not step.get("case_id"):
                    step["case_id"] = payload["reference_number"]
                break
        else:
            return
    with storage.edit_plan() as plan:
        knowledge.apply_auto_rules(plan)
