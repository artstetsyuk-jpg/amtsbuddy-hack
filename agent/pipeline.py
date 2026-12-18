"""One upload, handled in a fixed order. The model only explains the result."""

from agent import brain
from agent import config
from agent import intake
from agent import letter_decoder
from agent import storage
from agent import submission_pack
from agent import tools


def handle_upload(path, channel="web"):
    received = intake.receive_file(path)
    if not received.get("ok"):
        return {"reply": received.get("error") or "Could not read that file.", "type": None, "decode": None, "preflight": None, "draft": None, "pack": None}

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
    pack = None
    if _can_draft(preflight_result) and storage.list_letters():
        letters = storage.list_letters()
        letter = letters[-1] if letters else {}
        try:
            pack = submission_pack.build_submission_pack(
                storage.get_profile(),
                _pack_documents(),
                purpose="Nachreichung von Unterlagen",
                reference_number=letter.get("reference_number"),
                letter_date=letter.get("letter_date") or letter.get("date"),
                requested_types=letter.get("required_documents") or None,
                preflight_result=preflight_result,
                out_dir=str(config.OUTPUT_DIR),
            )
        except Exception as exc:
            pack = {"error": str(exc).splitlines()[0]}
        extra = [pack["pdf_path"]] if isinstance(pack, dict) and pack.get("pdf_path") else []
        try:
            draft = tools.run_tool("draft_email", {
                "purpose": "Nachreichung von Unterlagen",
                "extra_files": extra,
            })
        except Exception as exc:
            draft = {"ok": False, "error": str(exc).splitlines()[0]}

    storage.update_state(
        last_upload=received,
        last_decode=decode,
        last_preflight=preflight_result,
        last_draft=draft,
        last_pack=pack,
    )
    summary = _summary(received, decode, preflight_result, draft)
    prior = [("run_preflight", preflight_result)]
    if isinstance(draft, dict) and (draft.get("saved") or draft.get("ok")):
        prior.append(("draft_email", draft))
        prior.append(("save_gmail_draft", {"ok": True}))
    explained = brain.run_agent(event=summary, channel=channel, prior_turn=prior, allow_tools=False)
    reply = explained.get("reply") or ""
    if _explanation_failed(reply):
        reply = brain._close_reply(_fallback(received, decode, preflight_result, draft), prior)
        storage.replace_last_assistant(reply)
    return {
        "reply": reply,
        "type": received.get("type"),
        "decode": decode,
        "preflight": preflight_result,
        "draft": draft,
        "pack": pack,
    }


def _can_draft(preflight_result):
    return (preflight_result or {}).get("status") in ("green", "yellow")


def _pack_documents():
    documents = []
    for doc in storage.list_documents():
        if doc.get("replaced") or not doc.get("file_path"):
            continue
        documents.append({
            **doc,
            "doc_type": doc.get("type"),
            "file": doc.get("file_path"),
        })
    return documents


def _explanation_failed(reply):
    lowered = (reply or "").lower()
    return (
        "did not answer" in lowered
        or "the ai is busy" in lowered
        or "could not be reached" in lowered
        or "everything done so far is saved" in lowered
    )


def _summary(received, decode, preflight_result, draft):
    return _fallback(received, decode, preflight_result, draft)


def _fallback(received, decode, preflight_result, draft):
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
    for item in (preflight_result or {}).get("checks") or []:
        if item.get("status") in ("fail", "missing"):
            detail = (item.get("detail") or item.get("fix") or "").strip()
            if detail:
                parts.append(detail)
    if isinstance(draft, dict) and (draft.get("saved") or draft.get("ok")):
        subject = draft.get("subject") or "the reply"
        parts.append(f"A Gmail draft was saved ({subject}). It has not been sent.")
    elif status == "red":
        parts.append("No draft was made.")
    return " ".join(parts)
