"""Agent loop. Talks to an OpenAI-compatible chat API and runs tools."""

import json
import re
import time

import requests

from agent import config
from agent import prompts
from agent import storage
from agent import tools

RETRY_STATUSES = (429, 500, 503)
RETRY_WAITS = (5, 15)
NOT_BOOKED_YET = "👉 Not booked yet – press ✅ Book it"
DRAFT_IN_GMAIL = "The draft is in Gmail. Review it and send it yourself."
BOOKING_UNREAD = "I couldn't read the booking page right now. You can check citizen.bmi.gv.at yourself."
_NO_SLOTS = re.compile(r"no free slots|no free weekday|no slots|aren't any slots|no appointments", re.I)


class AIBusy(Exception):
    """The model could not answer. Work already saved stays saved."""


def _endpoint():
    base = (config.XAI_BASE_URL or "https://api.x.ai/v1").rstrip("/")
    return base + "/chat/completions"


def llm_call(messages, tool_defs=None):
    """POST chat completions. On 429/500/503 wait 5s, then 15s, then stop."""
    payload = {
        "model": config.GROK_MODEL,
        "messages": messages,
    }
    if tool_defs is not None:
        payload["tools"] = tool_defs
        payload["tool_choice"] = "auto"
    headers = {
        "Authorization": "Bearer " + config.XAI_API_KEY,
        "Content-Type": "application/json",
    }
    attempt = 0
    while True:
        try:
            response = requests.post(_endpoint(), headers=headers, json=payload, timeout=60)
        except requests.Timeout as exc:
            raise AIBusy("The AI did not answer in time. Everything done so far is saved.") from exc
        except requests.RequestException as exc:
            raise AIBusy("The AI could not be reached. Everything done so far is saved.") from exc
        if response.status_code in RETRY_STATUSES:
            if attempt >= len(RETRY_WAITS):
                raise AIBusy("The AI is busy right now. Everything done so far is saved.")
            time.sleep(RETRY_WAITS[attempt])
            attempt += 1
            continue
        if response.status_code >= 400:
            raise AIBusy(
                f"The AI returned status {response.status_code}. Everything done so far is saved."
            )
        try:
            data = response.json()
            return data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIBusy("The AI sent a reply I could not read. Everything done so far is saved.") from exc


def _fingerprint():
    plan = storage.get_plan()
    statuses = tuple(
        (step.get("id"), step.get("status")) for step in plan.get("steps", [])
    )
    vault_ids = tuple(doc.get("id") for doc in storage.list_documents())
    return (statuses, vault_ids)


def _parse_args(raw):
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    return json.loads(raw)


def _as_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _action_text(name, args, blocked):
    if blocked:
        return f"skipped repeated {name}"
    if name == "note":
        return "note: " + str(args.get("text") or "")
    if name == "get_plan":
        return "get_plan"
    return name


def _collect_confirmations(result, found):
    if not isinstance(result, dict):
        return
    one = result.get("confirmation")
    if one:
        found.append(one)
    extra = result.get("confirmations") or []
    if isinstance(extra, list):
        found.extend(extra)


def _only_prepared(plan):
    booking = False
    email = False
    for step in plan.get("steps", []):
        booking_info = step.get("booking") if isinstance(step.get("booking"), dict) else {}
        email_info = step.get("email") if isinstance(step.get("email"), dict) else {}
        booking_status = str(step.get("booking_status") or booking_info.get("status") or "")
        email_status = str(step.get("email_status") or email_info.get("status") or "")
        if booking_status in ("prepared", "ready") and not booking_info.get("confirmed"):
            booking = True
        if email_status in ("prepared", "ready", "draft") and not email_info.get("sent"):
            email = True
    return booking, email


def _draft_was_saved(result):
    return isinstance(result, dict) and bool(result.get("ok"))


def _draft_was_made(name, result):
    if name == "save_gmail_draft":
        return _draft_was_saved(result)
    if name != "draft_email" or not isinstance(result, dict):
        return False
    return bool(result.get("saved") or result.get("ok")) and bool(result.get("body") or result.get("saved"))


def _preflight_fixes(result):
    lines = []
    seen = set()
    items = result.get("blocking") or [
        item for item in (result.get("checks") or [])
        if item.get("status") in ("fail", "missing", "red")
    ]
    for item in items:
        fix = (item.get("fix") or item.get("detail") or "").strip()
        if not fix or fix in seen:
            continue
        seen.add(fix)
        lines.append("- " + fix)
    if not lines:
        missing = result.get("missing_documents") or []
        if missing:
            lines.append("- Missing: " + ", ".join(str(item) for item in missing))
    if not lines:
        return ""
    return "Fix these first:\n" + "\n".join(lines)


def _problem_items(result):
    items = result.get("blocking") or [
        item for item in (result.get("checks") or [])
        if item.get("status") in ("fail", "missing", "red")
    ]
    return [item for item in items if isinstance(item, dict)]


def _reply_names_problem(reply, result):
    """True when the reply already states the failed check, so we do not repeat it."""
    text = (reply or "").lower()
    compact = text.replace(" ", "").replace(",", "").replace(".", "")
    for item in _problem_items(result):
        for key in ("title", "detail", "fix"):
            piece = (item.get(key) or "").strip().lower()
            if len(piece) > 12 and piece in text:
                return True
        for number in re.findall(r"\d[\d\s.,]*\d", (item.get("detail") or "") + " " + (item.get("fix") or "")):
            digits = re.sub(r"\D", "", number)
            if len(digits) >= 4 and digits in compact:
                return True
    return False


def _hide_check_word(reply):
    return re.sub(r"\bpre-?\s*flight\b", "document check", reply or "", flags=re.I)


def _close_reply(reply, turn):
    """Facts from this turn's tools, added after the model stops."""
    reply = reply or ""
    saved = False
    made = False
    red = None
    for name, result in turn:
        if name == "save_gmail_draft" and _draft_was_saved(result):
            saved = True
        if _draft_was_made(name, result):
            made = True
        if name == "run_preflight" and isinstance(result, dict) and result.get("status") == "red":
            red = result
    reply = _one_gmail_line(reply, saved)
    if red and not made and not _reply_names_problem(reply, red):
        fixes = _preflight_fixes(red)
        if fixes and fixes not in reply:
            reply = (reply.rstrip() + "\n" + fixes).strip()
    return _hide_check_word(reply)


def _one_gmail_line(reply, saved):
    """Say the draft is in Gmail once, and only when it was saved."""
    kept = []
    seen = False
    for line in (reply or "").splitlines():
        if "the draft is in gmail" in line.lower():
            if saved and not seen:
                kept.append(DRAFT_IN_GMAIL)
                seen = True
            continue
        kept.append(line)
    if saved and not seen:
        kept.append(DRAFT_IN_GMAIL)
    return "\n".join(kept).strip()


def _honest_booking(reply, turn):
    """A booking error is not an empty calendar."""
    errored = False
    empty_list = False
    for name, result in turn:
        if name != "find_appointment" or not isinstance(result, dict):
            continue
        slots = result.get("slots")
        if result.get("ok") and isinstance(slots, list) and len(slots) == 0:
            empty_list = True
        if result.get("ok") is False or result.get("error"):
            errored = True
    if errored:
        return BOOKING_UNREAD
    if empty_list or not reply:
        return reply
    kept = [line for line in reply.splitlines() if not _NO_SLOTS.search(line)]
    return "\n".join(kept).strip()


def _guard_reply(reply):
    """The model must not claim a prepared booking or email is already done."""
    booking_prepared, email_prepared = _only_prepared(storage.get_plan())
    lower = (reply or "").lower()
    claimed = (booking_prepared and "booked" in lower) or (email_prepared and "sent" in lower)
    if claimed and NOT_BOOKED_YET not in (reply or ""):
        reply = ((reply or "").rstrip() + "\n" + NOT_BOOKED_YET).strip()
    return reply


def _history_messages():
    messages = []
    for item in storage.last_messages(12):
        role = item.get("role") or "user"
        if role not in ("system", "user", "assistant"):
            role = "user"
        messages.append({"role": role, "content": item.get("content") or ""})
    return messages


def _put_prompt_on_first_user_message(messages):
    """Gemini's OpenAI endpoint ignores the system role, so the prompt also leads the first user message."""
    prompt = prompts.SYSTEM_PROMPT.strip()
    if not prompt:
        return
    for message in messages:
        if message.get("role") != "user":
            continue
        content = message.get("content") or ""
        if not content.startswith(prompt):
            message["content"] = prompt + "\n\n" + content
        return


def run_agent(user_message=None, event=None, channel="web", max_steps=8, prior_turn=None, allow_tools=True):
    messages = [
        {"role": "system", "content": prompts.SYSTEM_PROMPT},
        {"role": "system", "content": "Current snapshot:\n" + prompts.build_context()},
    ]
    messages.extend(_history_messages())
    if user_message:
        messages.append({"role": "user", "content": user_message})
    if event:
        messages.append({"role": "user", "content": event})
    _put_prompt_on_first_user_message(messages)

    actions = []
    confirmations = []
    reply = ""
    seen = {}
    turn = list(prior_turn or [])

    for _ in range(max_steps):
        try:
            message = llm_call(messages, tools.TOOLS if allow_tools else None)
        except AIBusy as exc:
            reply = str(exc)
            break
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            reply = _as_text(message.get("content"))
            break
        messages.append({
            "role": "assistant",
            "content": _as_text(message.get("content")),
            "tool_calls": tool_calls,
        })
        for call in tool_calls:
            function = call.get("function") or {}
            name = function.get("name") or ""
            try:
                args = _parse_args(function.get("arguments"))
            except (TypeError, ValueError, json.JSONDecodeError):
                args = {}
                result = {"error": "could not read tool arguments"}
                blocked = False
            else:
                signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                current = _fingerprint()
                if signature in seen and seen[signature] == current:
                    result = {"message": "already done, do something else"}
                    blocked = True
                else:
                    try:
                        result = tools.run_tool(name, args)
                    except Exception as exc:
                        result = {"ok": False, "error": str(exc).splitlines()[0]}
                    seen[signature] = _fingerprint()
                    blocked = False
            if not blocked:
                turn.append((name, result))
            storage.append_activity({
                "tool": name,
                "args": args,
                "result": result,
                "text": _action_text(name, args, blocked),
            })
            actions.append(_action_text(name, args, blocked))
            _collect_confirmations(result, confirmations)
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id") or "",
                "name": name,
                "content": _as_text(result),
            })
    else:
        if not reply:
            reply = "I paused here. Everything done so far is saved."

    reply = _close_reply(reply, turn)
    reply = _guard_reply(reply)
    reply = _honest_booking(reply, turn)
    if user_message:
        storage.append_message({
            "role": "user",
            "content": user_message,
            "channel": channel,
        })
    if event:
        storage.append_message({"role": "user", "content": event, "channel": channel, "event": True})
    storage.append_message({
        "role": "assistant",
        "content": reply,
        "channel": channel,
        "actions": actions,
    })
    return {"reply": reply, "actions": actions, "confirmations": confirmations}
