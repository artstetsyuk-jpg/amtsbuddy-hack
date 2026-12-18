"""Offline end-to-end demo. No network unless --live and XAI_API_KEY are both set."""

import argparse
import json
import os
import shutil
import sys
from email.message import EmailMessage
from pathlib import Path

from agent import config
from agent import storage

PERSONS = {
    "olena": "1_Olena_nonEU_student",
    "lukas": "2_Lukas_EU_student",
    "priya": "3_Priya_just_arrived",
}

# Uploaded in Olena step 2 and named in the extension as already sent.
# The drafter's own word for a photo is "Lichtbild"; this scenario says "Foto".
STEP2_SENT = ("enrolment_confirmation", "study_success", "photo")
STEP2_SENT_LINE = "Studienbestätigung, Studienerfolgsnachweis, Foto"
SKIPPED = "skipped – module not merged yet"


class Step:
    def __init__(self, number, title, status, result):
        self.number = number
        self.title = title
        self.status = status
        self.result = result


class Run:
    def __init__(self, key, run_dir):
        self.key = key
        self.folder = config.BASE_DIR / "demo_people" / PERSONS[key]
        self.run_dir = run_dir
        self.steps = []
        self.files = []


def _tty():
    return sys.stdout.isatty()


def _paint(text, code):
    if not _tty():
        return text
    return f"\033[{code}m{text}\033[0m"


def _icon(status):
    icon = {"ok": "✅", "bad": "🚨", "skip": "⚠️"}.get(status, "⚠️")
    color = {"ok": "32", "bad": "31", "skip": "33"}.get(status, "33")
    return _paint(icon, color)


def _header(number, title):
    print(_paint(f"STEP {number} – {title}", "1"))


_KEEP_EMOJI = {ord("✅"), ord("⚠"), ord("🚨"), 0xFE0F}


def _plain(text):
    """Keep the three status marks. Drop every other symbol the tools decorate with."""
    kept = []
    for char in text or "":
        code = ord(char)
        if code in _KEEP_EMOJI or code < 0x2600:
            kept.append(char)
    return "".join(kept)


def _reply(text):
    print(_plain(text).strip() or "(no reply)")
    print()


def _one_line(text):
    line = " ".join((text or "").split())
    if len(line) > 110:
        return line[:107] + "..."
    return line


def explain_call(messages, tool_defs=None):
    """Plain English from the pipeline summary only. Never calls the network."""
    text = ""
    for message in reversed(messages or []):
        if message.get("role") == "user":
            text = message.get("content") or ""
            break
    if not isinstance(text, str):
        return {"role": "assistant", "content": "photo"}
    try:
        from agent import prompts
        prompt = (prompts.SYSTEM_PROMPT or "").strip()
    except ImportError:
        prompt = ""
    if prompt and text.startswith(prompt):
        text = text[len(prompt):].strip()
    return {"role": "assistant", "content": text}


def install_explainer(live):
    try:
        from agent import brain
    except ImportError:
        print(SKIPPED)
        return
    if live:
        print("Using the live model.")
        return
    brain.llm_call = explain_call


def point_at(run_dir):
    """Keep this run out of the real data/ folder."""
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    config.DATA_DIR = run_dir
    config.VAULT_DIR = run_dir / "vault"
    config.OUTPUT_DIR = run_dir / "output"
    config.ensure_dirs()


def _copy(src, dest_dir):
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    shutil.copy(src, dest)
    return dest


def load_persona(run):
    profile = json.loads((run.folder / "profile.json").read_text(encoding="utf-8"))
    storage.save_profile(profile)
    vault = run.folder / "already_in_vault"
    if not vault.is_dir():
        return
    for path in sorted(p for p in vault.iterdir() if p.is_file() and not p.name.startswith(".")):
        dest = _copy(path, run.run_dir / "sources" / "already_in_vault")
        doc_type = "photo" if path.stem == "passport_photo" else path.stem
        storage.add_document(doc_type, path.stem, str(dest))


def _stage(run, path):
    return _copy(Path(path), run.run_dir / "sources" / Path(path).parent.name)


def _run_step(run, number, title, func):
    _header(number, title)
    try:
        status, result = func()
    except ImportError:
        print(SKIPPED)
        status, result = "skip", SKIPPED
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}")
        status, result = "bad", f"{type(exc).__name__}: {exc}"
    run.steps.append(Step(number, title, status, result))
    print()
    return status


def _show_letter(result):
    _reply(result.get("reply"))
    kind = result.get("type")
    print(f"type: {kind}")
    if kind == "suspected_scam":
        verdict = (result.get("scam_check") or {}).get("verdict") or "likely_scam"
        print(f"verdict: {verdict}")
        return
    decode = result.get("decode") or {}
    urgent = decode.get("most_urgent") or {}
    print(f"authority: {decode.get('authority') or 'unknown'}")
    print(f"reference: {decode.get('reference_number') or 'unknown'}")
    print(f"deadline: {urgent.get('due_date') or 'unknown'}")
    days = urgent.get("days_left")
    print(f"days left: {days if days is not None else 'unknown'}")
    refund = decode.get("refund")
    if refund:
        print(f"refund: {refund}")


def _letter_line(result):
    if result.get("type") == "suspected_scam":
        return "stopped as suspected_scam"
    decode = result.get("decode") or {}
    urgent = decode.get("most_urgent") or {}
    authority = decode.get("authority") or "unknown authority"
    reference = decode.get("reference_number") or "no reference"
    due = urgent.get("due_date") or "no deadline"
    days = urgent.get("days_left")
    left = f", {days} days left" if days is not None else ""
    return f"{authority} {reference}, deadline {due}{left}"


def _upload_letter(run, path):
    from agent import pipeline
    staged = _stage(run, path)
    return pipeline.handle_upload(str(staged))


def _upload_doc(run, path):
    from agent import tools
    staged = _stage(run, path)
    result = tools.run_tool("receive_file", {"path": str(staged)})
    stored = "unknown"
    documents = storage.list_documents()
    if documents:
        stored = documents[-1].get("type") or stored
    _reply(result.get("reply") or result.get("summary") or result.get("error"))
    print(f"file: {Path(path).name}")
    print(f"stored as: {stored}")
    return result, stored


def _preflight():
    from agent import tools
    return tools.run_tool("run_preflight", {"procedure": "student_renewal"})


def _money_line(result):
    for item in (result or {}).get("checks") or []:
        if item.get("id") == "financial_minimum":
            return (item.get("detail") or "").strip()
    return ""


def _print_preflight(result):
    status = (result or {}).get("status") or "unknown"
    _reply((result or {}).get("summary_text"))
    print(f"Pre-flight: {status}")
    money = _money_line(result)
    if money:
        print(f"money: {money}")
    if status != "green":
        for item in (result or {}).get("checks") or []:
            if item.get("status") not in (None, "ok") and item.get("id") != "financial_minimum":
                detail = (item.get("detail") or "").strip()
                print(f"{item.get('id')}: {item.get('status')}: {detail}")
    return status, money


def _extension(reason, preflight):
    """Draft the Fristerstreckung. A statement that fails the minimum is still outstanding."""
    from agent import extension_request
    from agent import tools

    result = tools.run_tool("draft_extension_request", {"reason": reason})
    if result.get("status") == "ready" and result.get("body_de"):
        return result
    money = _money_line(preflight)
    short = "short by" in money
    if not short:
        return result
    letters = storage.list_letters()
    if not letters:
        return result
    letter = letters[-1]
    deadline = str(letter.get("deadline") or "")[:10]
    mapped = {
        "authority": letter.get("sender") or letter.get("authority") or "",
        "reference_number": letter.get("reference_number"),
        "letter_date": str(letter.get("letter_date") or letter.get("date") or "")[:10],
        "deadline": deadline,
        "letter_type": "request_documents",
        "deadlines": [{"due_date": deadline}] if deadline else [],
    }
    drafted = extension_request.draft_extension_request(
        storage.get_profile(), mapped, list(STEP2_SENT), ["financial_proof"], reason
    )
    body = drafted.get("body_de") or ""
    if "bereits heute:" in body:
        drafted["body_de"] = body.replace(
            body[body.index("bereits heute:"):].split(".", 1)[0],
            f"bereits heute: {STEP2_SENT_LINE}",
            1,
        )
    if drafted.get("status") == "ready":
        drafted["summary_en"] = (
            (drafted.get("summary_en") or "").strip()
            + " The statement already on file is short of the minimum, so the updated one is still outstanding."
        ).strip()
    return drafted


def _write_text(run, name, text):
    path = run.run_dir / name
    path.write_text(text, encoding="utf-8")
    run.files.append(str(path))
    return path


def _write_eml(run, draft):
    message = EmailMessage()
    message["X-AmtsBuddy"] = "1"
    message["Subject"] = draft.get("subject") or ""
    profile = storage.get_profile()
    sender = profile.get("email") or ""
    if sender:
        message["From"] = sender
    if draft.get("to"):
        message["To"] = draft["to"]
    message.set_content(draft.get("body") or "")
    path = run.run_dir / "draft.eml"
    path.write_bytes(message.as_bytes())
    run.files.append(str(path))
    return path


def _next_lines(actions):
    lines = []
    for event in actions[:3]:
        raw = str(event.get("date") or "")
        shown = raw
        if len(raw) >= 10 and raw[4] == "-":
            year, month, day = raw[:10].split("-")
            shown = f"{day}.{month}.{year}"
        lines.append(f"{shown} – {event.get('title')} ({event.get('status')})")
    return lines


def _timeline():
    from agent import tools
    return tools.run_tool("build_timeline", {})


def _remember_ics(run, result):
    path = (result or {}).get("ics_path")
    if path and Path(path).is_file():
        run.files.append(str(Path(path).resolve()))
        return True
    return False


def _print_summary(run):
    who = json.loads((run.folder / "profile.json").read_text(encoding="utf-8"))
    name = f"{who.get('first_name', run.key)} {who.get('last_name', '')}".strip()
    print(_paint(f"SUMMARY – {name}", "1"))
    for step in run.steps:
        print(f"{step.number:<4}{_icon(step.status)}  {_one_line(step.result)}")
    print("Files created:")
    if not run.files:
        print("(none)")
    for path in run.files:
        print(path)
    print()


def _ok(status, result):
    return status, result


def story_olena(run):
    folder = run.folder
    preflight = {}

    def letter():
        result = _upload_letter(run, folder / "letter_MA35_Nachreichung.pdf")
        _show_letter(result)
        decode = result.get("decode") or {}
        urgent = (decode.get("most_urgent") or {})
        if decode.get("authority") and decode.get("reference_number") and urgent.get("due_date"):
            return _ok("ok", _letter_line(result))
        return _ok("bad", _letter_line(result))

    def documents():
        names = (
            "study_success.pdf",
            "enrolment_confirmation.pdf",
            "passport_photo.jpg",
            "financial_proof.pdf",
        )
        stored = []
        for name in names:
            result, kind = _upload_doc(run, folder / "send_during_demo" / name)
            if not result.get("ok"):
                return _ok("bad", result.get("error") or f"could not store {name}")
            stored.append(kind)
        return _ok("ok", "stored " + ", ".join(stored))

    def preflight_red():
        nonlocal preflight
        preflight = _preflight()
        status, money = _print_preflight(preflight)
        if status == "red" and "short by" in money:
            return _ok("ok", money)
        return _ok("bad", money or f"Pre-flight: {status}")

    def extension():
        reason = json.loads((folder / "scenario.json").read_text(encoding="utf-8"))["extension_reason"]
        result = _extension(reason, preflight)
        _reply(result.get("summary_en"))
        subject = result.get("subject") or ""
        body = result.get("body_de") or ""
        print(f"subject: {subject or 'none'}")
        lines = [line for line in body.splitlines() if line.strip()]
        for line in lines[:6]:
            print(line)
        if result.get("status") == "ready" and subject and body:
            path = _write_text(run, "extension_request.txt", f"Subject: {subject}\n\n{body}\n")
            print(f"draft file: {path}")
            return _ok("ok", subject)
        return _ok("bad", result.get("summary_en") or "extension draft was not ready")

    def preflight_green():
        result, _kind = _upload_doc(run, folder / "fix_during_demo" / "financial_proof.pdf")
        if not result.get("ok"):
            return _ok("bad", result.get("error") or "could not store the updated statement")
        checked = _preflight()
        status, money = _print_preflight(checked)
        if status == "green":
            return _ok("ok", "Pre-flight: green")
        return _ok("bad", money or f"Pre-flight: {status}")

    def pack():
        from agent import tools
        letters = storage.list_letters()
        letter_row = letters[-1] if letters else {}
        result = tools.run_tool("build_submission_pack", {
            "purpose": "Nachreichung von Unterlagen",
            "reference_number": letter_row.get("reference_number"),
            "authority": letter_row.get("sender") or "MA 35",
            "letter_date": letter_row.get("letter_date"),
            "requested_types": letter_row.get("required_documents"),
        })
        pdf = result.get("pdf_path") or ""
        pages = result.get("page_count")
        _reply(result.get("summary_text") or result.get("error"))
        resolved = str(Path(pdf).resolve()) if pdf else ""
        print(f"pages: {pages}")
        print(f"pdf: {resolved}")
        if pdf and Path(pdf).is_file():
            run.files.append(resolved)
            return _ok("ok", f"{pages} pages, {resolved}")
        return _ok("bad", result.get("error") or "no pack PDF")

    def email():
        from agent import tools
        result = tools.run_tool("draft_email", {"purpose": "Nachreichung von Unterlagen"})
        subject = result.get("subject") or ""
        print(f"subject: {subject or 'none'}")
        if result.get("saved"):
            print("Draft saved, not sent")
            return _ok("ok", f"Draft saved, not sent: {subject}")
        path = _write_eml(run, result)
        print(f"Gmail is not configured – draft written to {path}, not sent")
        if subject and path.is_file():
            return _ok("ok", f"draft .eml, not sent: {subject}")
        return _ok("bad", result.get("error") or "no email draft")

    def timeline():
        result = _timeline()
        lines = _next_lines(result.get("next_actions") or [])
        _reply(result.get("summary_text"))
        for line in lines:
            print(line)
        saved = _remember_ics(run, result)
        print(f"ics: {result.get('ics_path')}")
        if saved and len(lines) >= 3:
            return _ok("ok", lines[0])
        if not saved:
            return _ok("bad", "no .ics file")
        return _ok("bad", f"only {len(lines)} next steps")

    def rent():
        from agent import tools
        result = tools.run_tool("check_rent", {"building": "neubau"})
        text = result.get("summary_text") or ""
        _reply(text)
        if text:
            return _ok("ok", text)
        return _ok("bad", "no rent summary")

    def scam():
        from agent import pipeline
        path = config.BASE_DIR / "demo_people" / PERSONS["lukas"] / "letter_SCAM_FinanzOnline_Rueckerstattung.pdf"
        result = pipeline.handle_upload(str(_stage(run, path)))
        _show_letter(result)
        if result.get("type") == "suspected_scam":
            return _ok("ok", "stopped as suspected_scam")
        return _ok("bad", f"scam letter was not stopped (type={result.get('type')})")

    _run_step(run, 1, "MA 35 letter", letter)
    _run_step(run, 2, "Documents for the Nachreichung", documents)
    _run_step(run, 3, "Pre-flight", preflight_red)
    _run_step(run, 4, "Extension request", extension)
    _run_step(run, 5, "Updated financial proof", preflight_green)
    _run_step(run, 6, "Submission pack", pack)
    _run_step(run, 7, "Email draft", email)
    _run_step(run, 8, "Timeline", timeline)
    _run_step(run, 9, "Rent check", rent)
    _run_step(run, 10, "Scam letter", scam)


def story_lukas(run):
    folder = run.folder

    def parking():
        result = _upload_letter(run, folder / "letter_Strafverfuegung_Parken.pdf")
        _show_letter(result)
        if result.get("type") == "suspected_scam":
            return _ok("bad", "parking letter was stopped as scam")
        decode = result.get("decode") or {}
        if decode.get("authority"):
            return _ok("ok", _letter_line(result))
        return _ok("bad", "parking letter was not decoded")

    def refund():
        result = _upload_letter(run, folder / "letter_Finanzamt_Bescheid_Gutschrift.pdf")
        _show_letter(result)
        if result.get("type") == "suspected_scam":
            return _ok("bad", "Finanzamt letter was stopped as scam")
        decode = result.get("decode") or {}
        if decode.get("authority"):
            return _ok("ok", _letter_line(result))
        return _ok("bad", "Finanzamt letter was not decoded")

    def timeline():
        result = _timeline()
        lines = _next_lines(result.get("next_actions") or [])
        _reply(result.get("summary_text"))
        for line in lines:
            print(line)
        eu = next(
            (
                event for event in (result.get("events") or [])
                if event.get("kind") == "eu_registration_deadline"
            ),
            None,
        )
        if eu:
            print(f"EU registration: {eu.get('date')} ({eu.get('status')})")
        saved = _remember_ics(run, result)
        print(f"ics: {result.get('ics_path')}")
        if saved and eu and len(lines) >= 3:
            return _ok("ok", f"EU registration {eu.get('date')}")
        if not eu:
            return _ok("bad", "no EU registration deadline")
        if not saved:
            return _ok("bad", "no .ics file")
        return _ok("bad", f"only {len(lines)} next steps")

    def scam():
        from agent import pipeline
        result = pipeline.handle_upload(str(_stage(
            run, folder / "letter_SCAM_FinanzOnline_Rueckerstattung.pdf"
        )))
        _show_letter(result)
        if result.get("type") == "suspected_scam":
            return _ok("ok", "stopped as suspected_scam")
        return _ok("bad", f"scam letter was not stopped (type={result.get('type')})")

    _run_step(run, 1, "Parking fine", parking)
    _run_step(run, 2, "Finanzamt refund", refund)
    _run_step(run, 3, "EU registration timeline", timeline)
    _run_step(run, 4, "Scam letter", scam)


def story_priya(run):
    folder = run.folder

    def timeline():
        result = _timeline()
        lines = _next_lines(result.get("next_actions") or [])
        _reply(result.get("summary_text"))
        for line in lines:
            print(line)
        melde = next(
            (
                event for event in (result.get("events") or [])
                if event.get("kind") == "meldezettel_deadline"
            ),
            None,
        )
        if melde:
            print(f"Meldezettel: {melde.get('date')} ({melde.get('status')})")
        saved = _remember_ics(run, result)
        print(f"ics: {result.get('ics_path')}")
        if saved and melde and melde.get("status") == "today" and len(lines) >= 3:
            return _ok("ok", f"Meldezettel {melde.get('date')} (today)")
        if not melde or melde.get("status") != "today":
            return _ok("bad", "Meldezettel deadline is not today")
        if not saved:
            return _ok("bad", "no .ics file")
        return _ok("bad", f"only {len(lines)} next steps")

    def office_letter(path):
        result = _upload_letter(run, path)
        _show_letter(result)
        if result.get("type") == "suspected_scam":
            return _ok("bad", f"{path.name} was stopped as scam")
        if result.get("type") or result.get("reply"):
            return _ok("ok", _letter_line(result))
        return _ok("bad", f"could not read {path.name}")

    def oegk():
        return office_letter(folder / "letter_OEGK_Mahnung.pdf")

    def orf():
        return office_letter(folder / "letter_OBS_ORF_Beitrag.pdf")

    def rent():
        from agent import tools
        result = tools.run_tool("check_rent", {
            "building": "altbau",
            "agent_fee_paid": 1440,
            "first_client": "landlord",
        })
        text = result.get("summary_text") or ""
        _reply(text)
        if text:
            return _ok("ok", text)
        return _ok("bad", "no rent summary")

    _run_step(run, 1, "Meldezettel deadline", timeline)
    _run_step(run, 2, "ÖGK reminder", oegk)
    _run_step(run, 3, "ORF letter", orf)
    _run_step(run, 4, "Rent check", rent)


STORIES = {
    "olena": story_olena,
    "lukas": story_lukas,
    "priya": story_priya,
}


def run_person(key, root):
    run_dir = Path(root) / key
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    point_at(run_dir)
    run = Run(key, run_dir)
    previous = Path.cwd()
    os.chdir(run_dir)
    try:
        who = json.loads((run.folder / "profile.json").read_text(encoding="utf-8"))
        name = f"{who.get('first_name', key)} {who.get('last_name', '')}".strip()
        print(_paint(f"{name} – offline demo", "1"))
        print(f"data: {run_dir}")
        print()
        load_persona(run)
        STORIES[key](run)
        _print_summary(run)
    finally:
        os.chdir(previous)
    if any(step.status != "ok" for step in run.steps):
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the AmtsBuddy demo offline.")
    parser.add_argument("person", choices=["olena", "lukas", "priya", "all"])
    parser.add_argument("--live", action="store_true", help="Use the real model if XAI_API_KEY is set.")
    parser.add_argument("--out", help="Parent folder for the isolated run. Defaults to output/demo_run.")
    args = parser.parse_args(argv)
    root = Path(args.out or os.environ.get("AMTSBUDDY_DEMO_ROOT") or (config.BASE_DIR / "output" / "demo_run"))
    live = bool(args.live and config.XAI_API_KEY)
    if args.live and not config.XAI_API_KEY:
        print("No API key set, so this run stays offline.")
    install_explainer(live)
    keys = ["olena", "lukas", "priya"] if args.person == "all" else [args.person]
    failed = False
    for key in keys:
        if run_person(key, root) != 0:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
