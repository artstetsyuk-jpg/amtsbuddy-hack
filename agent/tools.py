"""Tools the agent can call. Each one has a function and a JSON schema."""

from pathlib import Path

from agent import booking
from agent import config
from agent import extension_request
from agent import rent_check
from agent import scam_check
from agent import timeline
from agent import facts
from agent import submission_pack
from agent import gmail
from agent import letter_decoder
from agent import preflight
from agent import intake
from agent import knowledge
from agent import storage

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_plan",
            "description": "Read the person's current plan, including every step and its status.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "note",
            "description": "Remember a short fact or decision for this person.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "The note to save."}},
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_plan",
            "description": "Create the Vienna paperwork plan for this person from their situation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "citizenship": {"type": "string", "description": "eu, non_eu, or at."},
                    "role": {"type": "string", "description": "student or another role."},
                    "move_in_date": {"type": "string", "description": "Move-in date, YYYY-MM-DD or DD.MM.YYYY."},
                    "permit_valid_until": {"type": "string", "description": "Residence permit expiry, or empty."},
                    "address_street": {"type": "string"},
                    "address_zip": {"type": "string", "description": "Vienna postcode, for example 1220."},
                    "already_done": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Step ids the person already finished.",
                    },
                },
                "required": [
                    "citizenship",
                    "role",
                    "move_in_date",
                    "permit_valid_until",
                    "address_street",
                    "address_zip",
                ],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_documents",
            "description": "Compare the vault with one step: what is valid today, what is missing, and what expires too soon.",
            "parameters": {
                "type": "object",
                "properties": {"step_id": {"type": "string"}},
                "required": ["step_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": "Ask the person one question and optionally request documents. This message is sent to them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "step_id": {"type": "string"},
                    "question": {"type": "string"},
                    "documents": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["step_id", "question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_step",
            "description": "Update a step's note, case id, or status. You cannot mark real-world steps done or submitted.",
            "parameters": {
                "type": "object",
                "properties": {
                    "step_id": {"type": "string"},
                    "status": {"type": "string"},
                    "note": {"type": "string"},
                    "case_id": {"type": "string"},
                },
                "required": ["step_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_office",
            "description": "Find the office for a step: address, opening hours, and a maps link for this person's district.",
            "parameters": {
                "type": "object",
                "properties": {"step_id": {"type": "string"}},
                "required": ["step_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_rules",
            "description": "Look up a Vienna paperwork rule from the knowledge base, with official source links.",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_step",
            "description": "Add a known step such as id_austria, including its documents, office and sources.",
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a PDF, JPG, PNG or TXT file. Images are sent to the model as images.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "classify_document",
            "description": "Classify document text. Email addresses and dates must be copied from the text, never guessed.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "receive_file",
            "description": "Read a file the person sent, save it in the vault, and if it is an official letter link it to the plan.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_email",
            "description": "Write a formal German email draft for a step or letter. Does not send it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "step_id": {"type": "string"},
                    "letter_id": {"type": "string"},
                    "purpose": {"type": "string"},
                },
                "required": ["purpose"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_appointment",
            "description": "Fill the ID Austria booking form and read the earliest slots. Never presses Book.",
            "parameters": {
                "type": "object",
                "properties": {
                    "person_id": {"type": "string"},
                    "station": {"type": "string"},
                },
                "required": ["person_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_gmail_draft",
            "description": "Save a finished draft into the Gmail Drafts folder over IMAP. Does not send it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["subject", "body"],
                "additionalProperties": False,
            },
        },
    },
]

TOOLS.append(letter_decoder.TOOL_SCHEMA)
TOOLS.append(preflight.TOOL_SCHEMA)
TOOLS.append(facts.TOOL_SCHEMA)
TOOLS.append(submission_pack.TOOL_SCHEMA)
TOOLS += [extension_request.TOOL_SCHEMA]
TOOLS += [timeline.TOOL_SCHEMA, rent_check.TOOL_SCHEMA, scam_check.TOOL_SCHEMA]


def _iso_date(value):
    parsed = knowledge.parse_date(value)
    if parsed:
        return parsed.isoformat()
    if isinstance(value, str) and len(value) >= 10:
        return value[:10]
    return None


def _vault_docs():
    return [
        {**doc, "doc_type": doc.get("type"), "file": doc.get("file_path")}
        for doc in storage.list_documents()
        if not doc.get("replaced")
    ]


def _letters_for_timeline():
    out = []
    for letter in storage.list_letters():
        due = _iso_date(letter.get("deadline"))
        out.append({
            "authority": letter.get("authority") or letter.get("sender") or "An office",
            "reference_number": letter.get("reference_number"),
            "letter_type": "request_documents",
            "deadlines": [{"due_date": due}] if due else [],
        })
    return out


def _run_timeline(args):
    out_path = Path(config.DATA_DIR) / "output" / "amtsbuddy.ics"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return timeline.run_tool(args or {}, storage.get_profile(), _vault_docs(),
                             _letters_for_timeline(), out_path=str(out_path))


def _run_rent_check(args):
    contract_doc = next((d for d in _vault_docs() if d.get("doc_type") == "rental_contract"), None)
    if not contract_doc or not contract_doc.get("file"):
        return {"summary_text": "Send me your rental contract first, then I can check it.", "findings": []}
    try:
        contract = rent_check.extract_contract(contract_doc["file"])
    except Exception:
        return {"summary_text": "I could not read the rental contract. Please send a clearer PDF.", "findings": []}
    return rent_check.run_tool(args or {}, contract)


def get_plan():
    return storage.get_plan()


def note(text):
    return {"noted": text}


def _step(plan, step_id):
    for step in plan.get("steps") or []:
        if step.get("id") == step_id:
            return step
    return None


def build_plan(citizenship, role, move_in_date, permit_valid_until, address_street, address_zip, already_done=None):
    citizenship = knowledge.normalize_citizenship(citizenship)
    role = knowledge.normalize_role(role)
    already_done = list(already_done or [])
    profile = storage.get_profile()
    profile.update({
        "citizenship": citizenship,
        "role": role,
        "move_in": knowledge._iso(move_in_date) or move_in_date,
        "permit_valid_until": knowledge._iso(permit_valid_until) or "",
        "address_street": address_street,
        "address_zip": str(address_zip),
        "already_done": already_done,
    })
    storage.save_profile(profile)
    with storage.edit_plan() as plan:
        plan["steps"] = [
            knowledge.make_step(key, profile, already_done)
            for key in knowledge.STEP_ORDER
            if knowledge.applies(key, citizenship, role)
        ]
        knowledge.apply_auto_rules(plan)
        return {"ok": True, "steps": plan["steps"]}


def check_documents(step_id):
    with storage.edit_plan() as plan:
        step = _step(plan, step_id)
        if not step:
            return {"ok": False, "error": f"Unknown step: {step_id}"}
        knowledge.apply_auto_rules(plan)
        step = _step(plan, step_id)
        return {
            "ok": True,
            "step_id": step_id,
            "have": step.get("documents_have") or [],
            "missing": step.get("documents_missing") or [],
            "warnings": step.get("warnings") or [],
            "status": step.get("status"),
        }


def ask_user(step_id, question, documents=None):
    requested = list(documents or [])
    with storage.edit_plan() as plan:
        step = _step(plan, step_id)
        if not step:
            return {"ok": False, "error": f"Unknown step: {step_id}"}
        step["status"] = "waiting_for_you"
        step["waiting_question"] = question
        step["requested_documents"] = requested
        knowledge.apply_auto_rules(plan)
        step = _step(plan, step_id)
    return {
        "ok": True,
        "step_id": step_id,
        "question": step.get("waiting_question") or question,
        "documents": requested,
        "status": step.get("status"),
        "send_to_person": True,
    }


def update_step(step_id, status=None, note=None, case_id=None):
    with storage.edit_plan() as plan:
        step = _step(plan, step_id)
        if not step:
            return {"ok": False, "error": f"Unknown step: {step_id}"}
        spec = knowledge.STEPS.get(step_id, {})
        real_world = spec.get("done_when_doc") is None
        if status == "submitted" or (status == "done" and real_world):
            if note is not None:
                step["note"] = note
            if case_id is not None:
                step["case_id"] = case_id
            knowledge.apply_auto_rules(plan)
            return {
                "ok": False,
                "error": "Only the person can mark this done. The agent cannot mark it done or submitted.",
                "status": _step(plan, step_id).get("status"),
            }
        if status:
            step["status"] = status
        if note is not None:
            step["note"] = note
        if case_id is not None:
            step["case_id"] = case_id
        knowledge.apply_auto_rules(plan)
        step = _step(plan, step_id)
        return {"ok": True, "step_id": step_id, "status": step.get("status")}


def find_office(step_id):
    if step_id not in knowledge.STEPS:
        return {"ok": False, "error": f"Unknown step: {step_id}"}
    office = knowledge.office_for(step_id, storage.get_profile())
    return {"ok": True, "step_id": step_id, **office}


def lookup_rules(topic):
    return knowledge.lookup_rules(topic)


def add_step(key):
    return knowledge.add_step(key)


def run_tool(name, args):
    if name == "lookup_facts":
        return facts.run_tool(args, storage.get_profile())
    if name == "decode_letter":
        args = dict(args or {})
        args.setdefault("vault_doc_types", [d.get("type") for d in storage.list_documents()])
        return letter_decoder.run_tool(args)
    if name == "run_preflight":
        docs = []
        for d in storage.list_documents():
            if d.get("replaced"):
                continue
            doc = {
                **d,
                "doc_type": d.get("type"),
                "file": d.get("file_path"),
                "address_on_doc": d.get("address"),
            }
            path = d.get("file_path")
            if path and Path(path).suffix.lower() == ".pdf":
                extracted = preflight.extract_document_fields(path)
                for key, value in extracted.items():
                    if value not in (None, "") and not doc.get(key):
                        doc[key] = value
            docs.append(doc)
        return preflight.run_tool(args, storage.get_profile(), docs)
    if name == "build_submission_pack":
        docs = [{**d, "doc_type": d.get("type"), "file": d.get("file_path")} for d in storage.list_documents()]
        return submission_pack.run_tool(args, storage.get_profile(), docs)
    if name == "build_timeline":
        return _run_timeline(args)
    if name == "check_rent":
        return _run_rent_check(args)
    if name == "check_authenticity":
        return scam_check.run_tool(args or {})
    if name == "draft_extension_request":
        letters = storage.list_letters()
        if not letters:
            return {"status": "not_possible", "summary_en": "No letter to answer yet."}
        letter = letters[-1]
        deadline = _iso_date(letter.get("deadline"))
        mapped = {
            "authority": letter.get("authority") or letter.get("sender") or "",
            "reference_number": letter.get("reference_number"),
            "letter_date": _iso_date(letter.get("letter_date") or letter.get("date")),
            "deadline": deadline,
            "letter_type": "request_documents",
            "deadlines": [{"due_date": deadline}],
        }
        vault_doc_types = [
            doc.get("type") for doc in storage.list_documents() if not doc.get("replaced")
        ]
        return extension_request.run_tool(
            args,
            storage.get_profile(),
            mapped,
            vault_doc_types,
            letter.get("required_documents") or [],
        )
    args = args or {}
    if name == "get_plan":
        return get_plan()
    if name == "note":
        return note(args.get("text") or "")
    if name == "build_plan":
        return build_plan(
            citizenship=args.get("citizenship"),
            role=args.get("role"),
            move_in_date=args.get("move_in_date"),
            permit_valid_until=args.get("permit_valid_until"),
            address_street=args.get("address_street"),
            address_zip=args.get("address_zip"),
            already_done=args.get("already_done"),
        )
    if name == "check_documents":
        return check_documents(args.get("step_id"))
    if name == "ask_user":
        return ask_user(args.get("step_id"), args.get("question") or "", args.get("documents"))
    if name == "update_step":
        return update_step(
            args.get("step_id"),
            status=args.get("status"),
            note=args.get("note"),
            case_id=args.get("case_id"),
        )
    if name == "find_office":
        return find_office(args.get("step_id"))
    if name == "lookup_rules":
        return lookup_rules(args.get("topic"))
    if name == "add_step":
        return add_step(args.get("key"))
    if name == "read_file":
        return intake.read_file(args.get("path"))
    if name == "classify_document":
        return intake.classify_document(args.get("text") or "")
    if name == "receive_file":
        return intake.receive_file(args.get("path"))
    if name == "draft_email":
        step_id = args.get("step_id") or None
        letter_id = args.get("letter_id") or None
        if not step_id and not letter_id:
            letters = storage.list_letters()
            if not letters:
                return {"ok": False, "error": "No letter to draft from."}
            letter_id = letters[-1].get("id")
        return gmail.draft_email(
            step_id=step_id,
            letter_id=letter_id,
            purpose=args.get("purpose") or "",
            extra_files=args.get("extra_files"),
        )
    if name == "save_gmail_draft":
        return gmail.save_gmail_draft(args)
    if name == "find_appointment":
        return booking.find_appointment(args.get("person_id"), station=args.get("station"))
    return {"error": f"unknown tool: {name}"}
