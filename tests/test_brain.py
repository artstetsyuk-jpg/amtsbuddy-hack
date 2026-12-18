"""Agent loop with a fake model. No network."""

import json
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import brain
from agent import config
from agent import prompts
from agent import storage


class _Response:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _use_temp_data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def test_system_prompt_is_the_file():
    text = (config.BASE_DIR / "docs" / "system_prompt.txt").read_text(encoding="utf-8")
    assert prompts.SYSTEM_PROMPT == text
    assert "You are AmtsBuddy" in prompts.SYSTEM_PROMPT


def test_context_keeps_only_emails_written_in_the_letter():
    folder, previous = _use_temp_data()
    try:
        storage.save_letter({
            "id": "letter-1",
            "reference_number": "GZ MA35-9/2814467-2026",
            "letter_date": "04.12.2026",
            "text": "Please reply to ma35@example.com by 22.12.2026.",
            "reply_emails": ["ma35@example.com", "invented@example.com"],
        })
        with storage.edit_plan() as plan:
            plan["steps"] = [{
                "id": "residence_permit_renewal",
                "title": "MA 35",
                "status": "open",
                "deadline": "2026-12-22",
                "documents_have": ["passport"],
                "documents_missing": ["financial_proof"],
                "waiting_question": None,
                "letter_id": "letter-1",
            }]
        snapshot = json.loads(prompts.build_context())
        letter = snapshot["plan"][0]["letter"]
        assert letter["reference_number"] == "GZ MA35-9/2814467-2026"
        assert letter["letter_date"] == "04.12.2026"
        assert letter["reply_emails"] == ["ma35@example.com"]
        assert snapshot["today"]
        assert "profile" in snapshot
        assert snapshot["vault"] == []
    finally:
        _restore(folder, previous)


def test_run_agent_tool_then_text(monkeypatch=None):
    folder, previous = _use_temp_data()
    calls = {"n": 0}

    def fake_llm(messages, tool_defs):
        calls["n"] += 1
        assert any(item["function"]["name"] == "get_plan" for item in tool_defs)
        assert messages[0]["content"].startswith("You are AmtsBuddy")
        assert messages[0]["content"] == prompts.SYSTEM_PROMPT
        assert "Current snapshot:" in messages[1]["content"]
        first_user = next(item for item in messages if item["role"] == "user")
        assert first_user["content"].startswith(prompts.SYSTEM_PROMPT.strip())
        assert first_user["content"].endswith("Hi, what can you do?")
        if calls["n"] == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "note", "arguments": json.dumps({"text": "said hello"})},
                }],
            }
        tool_msg = messages[-1]
        assert tool_msg["role"] == "tool"
        assert "said hello" in tool_msg["content"]
        return {"role": "assistant", "content": "Noted. Say hi back when you can.", "tool_calls": None}

    original = brain.llm_call
    brain.llm_call = fake_llm
    posted = {"called": False}

    def fail_post(*args, **kwargs):
        posted["called"] = True
        raise AssertionError("network")

    original_post = brain.requests.post
    brain.requests.post = fail_post
    try:
        result = brain.run_agent(user_message="Hi, what can you do?", channel="web")
        assert posted["called"] is False
        assert result["reply"] == "Noted. Say hi back when you can."
        assert result["actions"] == ["note: said hello"]
        assert result["confirmations"] == []
        activity = storage.last_activity(5)
        assert activity[-1]["tool"] == "note"
        assert activity[-1]["result"]["noted"] == "said hello"
        history = storage.last_messages(5)
        assert history[0]["content"] == "Hi, what can you do?"
        assert history[1]["content"] == result["reply"]
        assert history[1]["actions"] == ["note: said hello"]
    finally:
        brain.llm_call = original
        brain.requests.post = original_post
        _restore(folder, previous)


def test_repeated_tool_is_blocked_until_data_changes():
    folder, previous = _use_temp_data()
    calls = {"n": 0}

    def fake_llm(messages, tool_defs):
        calls["n"] += 1
        if calls["n"] < 3:
            return {
                "tool_calls": [{
                    "id": f"call_{calls['n']}",
                    "type": "function",
                    "function": {"name": "get_plan", "arguments": "{}"},
                }]
            }
        blocked = messages[-1]["content"]
        assert "already done, do something else" in blocked
        return {"content": "I already looked.", "tool_calls": None}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        result = brain.run_agent(event="Daily check", channel="telegram")
        assert result["reply"] == "I already looked."
        assert result["actions"][0] == "get_plan"
        assert result["actions"][1] == "skipped repeated get_plan"
        assert "already done" in storage.last_activity(5)[-1]["result"]["message"]
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def test_llm_call_retries_then_raises():
    folder, previous = _use_temp_data()
    statuses = [429, 500, 503]
    sleeps = []
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["url"] = url
        seen["timeout"] = timeout
        seen["tool_choice"] = json["tool_choice"]
        seen["has_tools"] = "tools" in json
        assert headers["Authorization"].startswith("Bearer ")
        code = statuses.pop(0)

        class Response:
            status_code = code

            def json(self):
                return {}

        return Response()

    original_post = brain.requests.post
    original_sleep = brain.time.sleep
    original_base = config.XAI_BASE_URL
    brain.requests.post = fake_post
    brain.time.sleep = lambda seconds: sleeps.append(seconds)
    config.XAI_BASE_URL = "https://example.test/v1"
    try:
        try:
            brain.llm_call([{"role": "user", "content": "hi"}], [])
            raise AssertionError("expected AIBusy")
        except brain.AIBusy as exc:
            assert "saved" in str(exc).lower()
        assert sleeps == [5, 15]
        assert seen["url"] == "https://example.test/v1/chat/completions"
        assert seen["timeout"] == 60
        assert seen["tool_choice"] == "auto"
        assert seen["has_tools"] is True
    finally:
        brain.requests.post = original_post
        brain.time.sleep = original_sleep
        config.XAI_BASE_URL = original_base
        _restore(folder, previous)


def test_prepared_booking_cannot_be_called_booked():
    folder, previous = _use_temp_data()

    def fake_llm(messages, tool_defs):
        return {"content": "I booked the appointment for you.", "tool_calls": None}

    original = brain.llm_call
    brain.llm_call = fake_llm
    try:
        with storage.edit_plan() as plan:
            plan["steps"] = [{
                "id": "id_austria",
                "status": "ready",
                "booking_status": "prepared",
                "booking": {"status": "prepared", "confirmed": False},
            }]
        result = brain.run_agent(user_message="Did you book it?")
        assert result["reply"].endswith(brain.NOT_BOOKED_YET)
        assert "I booked the appointment for you." in result["reply"]
    finally:
        brain.llm_call = original
        _restore(folder, previous)


def _scripted_agent(replies, tool_results):
    calls = {"n": 0}
    original_llm = brain.llm_call
    original_tool = brain.tools.run_tool

    def fake_llm(messages, tool_defs):
        calls["n"] += 1
        return replies[calls["n"] - 1]

    def fake_tool(name, args):
        return tool_results[name]

    brain.llm_call = fake_llm
    brain.tools.run_tool = fake_tool
    return original_llm, original_tool


def test_closing_lines_for_saved_draft_and_red_preflight():
    folder, previous = _use_temp_data()
    try:
        original_llm, original_tool = _scripted_agent(
            [
                {
                    "tool_calls": [{
                        "id": "call_draft",
                        "type": "function",
                        "function": {"name": "save_gmail_draft", "arguments": "{}"},
                    }],
                },
                {"content": "The reply is ready for you.", "tool_calls": None},
            ],
            {"save_gmail_draft": {"ok": True, "folder": "[Gmail]/Drafts"}},
        )
        try:
            saved = brain.run_agent(user_message="Please draft the MA 35 reply.")
        finally:
            brain.llm_call = original_llm
            brain.tools.run_tool = original_tool
        assert saved["reply"].endswith(brain.DRAFT_IN_GMAIL)
        assert saved["reply"].count(brain.DRAFT_IN_GMAIL) == 1

        original_llm, original_tool = _scripted_agent(
            [
                {"content": "The draft is in Gmail. Review it and send it yourself.", "tool_calls": None},
            ],
            {},
        )
        try:
            already = brain.run_agent(user_message="Again")
        finally:
            brain.llm_call = original_llm
            brain.tools.run_tool = original_tool
        assert already["reply"].count(brain.DRAFT_IN_GMAIL) == 1

        red = {
            "status": "red",
            "blocking": [
                {"status": "fail", "fix": "Add 1820.96 € so the balance covers 722.58 € × 12 = 8,670.96 €."},
                {"status": "missing", "fix": "Add a biometric photo, 35×45 mm."},
                {"status": "missing", "fix": "Add a biometric photo, 35×45 mm."},
            ],
        }
        original_llm, original_tool = _scripted_agent(
            [
                {
                    "tool_calls": [{
                        "id": "call_check",
                        "type": "function",
                        "function": {"name": "run_preflight", "arguments": "{}"},
                    }],
                },
                {"content": "I looked at the documents.", "tool_calls": None},
            ],
            {"run_preflight": red},
        )
        try:
            stopped = brain.run_agent(user_message="Prepare the reply.")
        finally:
            brain.llm_call = original_llm
            brain.tools.run_tool = original_tool
        assert brain.DRAFT_IN_GMAIL not in stopped["reply"]
        assert "1820.96 €" in stopped["reply"]
        assert "35×45 mm" in stopped["reply"]
        assert stopped["reply"].count("35×45 mm") == 1
    finally:
        _restore(folder, previous)


def test_booking_error_does_not_claim_an_empty_calendar():
    folder, previous = _use_temp_data()
    try:
        original_llm, original_tool = _scripted_agent(
            [
                {
                    "tool_calls": [{
                        "id": "call_slots",
                        "type": "function",
                        "function": {"name": "find_appointment", "arguments": "{}"},
                    }],
                },
                {"content": "No free slots found at any station.", "tool_calls": None},
            ],
            {"find_appointment": {"ok": False, "reply": "could not find the state dropdown"}},
        )
        try:
            failed = brain.run_agent(user_message="Find me an ID Austria appointment")
        finally:
            brain.llm_call = original_llm
            brain.tools.run_tool = original_tool
        assert failed["reply"] == brain.BOOKING_UNREAD
        assert "no free slots" not in failed["reply"].lower()

        original_llm, original_tool = _scripted_agent(
            [
                {
                    "tool_calls": [{
                        "id": "call_slots",
                        "type": "function",
                        "function": {"name": "find_appointment", "arguments": "{}"},
                    }],
                },
                {"content": "No free slots in the next weeks.", "tool_calls": None},
            ],
            {"find_appointment": {"ok": True, "slots": []}},
        )
        try:
            empty = brain.run_agent(user_message="Find me an ID Austria appointment")
        finally:
            brain.llm_call = original_llm
            brain.tools.run_tool = original_tool
        assert "No free slots" in empty["reply"]
        assert brain.BOOKING_UNREAD not in empty["reply"]
    finally:
        _restore(folder, previous)


if __name__ == "__main__":
    test_system_prompt_is_the_file()
    test_context_keeps_only_emails_written_in_the_letter()
    test_run_agent_tool_then_text()
    test_repeated_tool_is_blocked_until_data_changes()
    test_llm_call_retries_then_raises()
    test_prepared_booking_cannot_be_called_booked()
    test_closing_lines_for_saved_draft_and_red_preflight()
    test_booking_error_does_not_claim_an_empty_calendar()
    print("OK: fake llm_call, tool then text, duplicate blocked, retries, no network")
