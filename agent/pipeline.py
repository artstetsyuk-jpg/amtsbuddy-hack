"""One upload, handled in a fixed order. The model only explains the result."""

from agent import brain
from agent import intake
from agent import letter_decoder
from agent import storage
from agent import tools


def handle_upload(path, channel="web"):
    received = intake.receive_file(path)
    if not received.get("ok"):
        return {"reply": received.get("error") or "Could not read that file.", "type": None, "decode": None, "preflight": None, "draft": None}

    decode = None
    if received.get("type") == "official_letter":
        text = intake.read_file(path).get("text") or ""
        decode = letter_decoder.run_tool({
            "text": text,
            "letter_date": received.get("issue_date"),
            "vault_doc_types": [doc.get("type") for doc in storage.list_documents()],
        })

    preflight_result = tools.run_tool("run_preflight", {"procedure": "student_renewal"})
    draft = None
    if preflight_result.get("status") == "green" and storage.list_letters():
        draft = tools.run_tool("draft_email", {"purpose": "Nachreichung von Unterlagen"})
        pack = getattr(tools, "build_submission_pack", None)
        if pack is None:
            try:
                from agent import submission
                pack = getattr(submission, "build_submission_pack", None)
            except ImportError:
                pack = None
        if pack:
            pack()

    storage.update_state(
        last_upload=received,
        last_decode=decode,
        last_preflight=preflight_result,
        last_draft=draft,
    )
    summary = _summary(received, decode, preflight_result, draft)
    prior = [("run_preflight", preflight_result)]
    if isinstance(draft, dict) and (draft.get("saved") or draft.get("ok")):
        prior.append(("draft_email", draft))
        prior.append(("save_gmail_draft", {"ok": True}))
    explained = brain.run_agent(event=summary, channel=channel, prior_turn=prior, allow_tools=False)
    return {
        "reply": explained.get("reply") or "",
        "type": received.get("type"),
        "decode": decode,
        "preflight": preflight_result,
        "draft": draft,
    }


def _summary(received, decode, preflight_result, draft):
    parts = [f"A file was uploaded and classified as {received.get('type')}."]
    if decode:
        due = (decode.get("most_urgent") or {}).get("due_date")
        if due:
            parts.append(f"The letter was decoded. Deadline {due}.")
        else:
            parts.append("The letter was decoded.")
    status = (preflight_result or {}).get("status")
    if status:
        parts.append(f"Pre-flight is {status}.")
    if isinstance(draft, dict) and (draft.get("saved") or draft.get("ok")):
        parts.append("A Gmail draft was saved and has not been sent.")
    elif status == "red":
        parts.append("No draft was made.")
    return " ".join(parts)
