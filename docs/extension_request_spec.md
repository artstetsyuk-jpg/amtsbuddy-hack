# Extension request (Fristerstreckung) – spec for `agent/extension_request.py`

When a deadline set by the authority is close and documents are still missing, the agent prepares a
formal German request for more time – as a draft. It turns "you'll miss the deadline" into "here's
what to do". Deterministic: **no AI calls, no network.** Tests: `tests/test_extension_request.py`.

## The legal rules the code must follow (Austrian AVG)

1. **Only deadlines set by the authority can be extended** (e.g. a request to submit missing
   documents – Nachreichung / Mängelbehebung, § 13 Abs 3 AVG – or to comment – Stellungnahme).
   Deadlines set by law (§ 33 Abs 4 AVG) **cannot** be extended: appeal periods (Einspruch against a
   fine, Beschwerde against a decision). For those the module refuses and explains.
2. **There is no legal right to an extension.** The authority may say no.
3. **A request does NOT stop the deadline.** It must be sent before the deadline, and the person should
   send every document they already have right away.
4. **The reason must be concrete.** Vague requests are refused by authorities. The module never
   invents a reason – it comes from the person. Without a usable reason it asks for one.
5. A deadline that has already passed cannot be extended → refuse, point to advice.

Sources: § 33 AVG (https://www.ris.bka.gv.at/NormDokument.wxe?Abfrage=Bundesnormen&Gesetzesnummer=10005768&Paragraf=33),
VwGH case law on § 33 Abs 4 / § 13 Abs 3 AVG.

## Public API

```python
assess_extension(letter_type: str, deadline: str, today: str | None = None) -> dict
# {"possible": bool, "kind": "authority" | "statutory" | "passed" | "unknown",
#  "explanation": str (English, one or two sentences), "source_url": str}
```
- `letter_type` uses the Letter Decoder's values.
  `request_documents`, `hearing_request` → kind `authority`, possible True.
  `fine`, `decision`, `rejection` → kind `statutory`, possible False, explanation mentions that
  appeal periods are set by law and cannot be extended, and to get advice (ÖH Beratung / Arbeiterkammer).
  anything else → kind `unknown`, possible False, explanation: check the letter / ask the office.
- If `today` > `deadline` → kind `passed`, possible False (checked first).
- `deadline`, `today`: "YYYY-MM-DD". `today` defaults to today in Europe/Vienna.

```python
should_suggest_extension(deadline: str, today: str | None, preflight_status: str | None,
                         missing_count: int) -> bool
```
True if 0 <= days left <= 7 AND (preflight_status == "red" OR missing_count > 0).

```python
draft_extension_request(profile: dict, letter: dict, sending_now: list[str], still_missing: list[str],
                        reason: str | None, requested_until: str | None = None,
                        today: str | None = None) -> dict
```
- `profile`: demo_people profile.json format (`first_name`, `last_name`, `date_of_birth` TT.MM.JJJJ or ISO).
- `letter`: `{"authority", "reference_number", "letter_date", "deadline", "letter_type"}` (dates ISO;
  reference_number/letter_date may be None – never invent them).
- `sending_now` / `still_missing`: vault doc types (`passport`, `study_success`, `financial_proof`, …).

Returns:
```python
{
  "status": "ready" | "needs_reason" | "not_possible",
  "subject": str | None,
  "body_de": str | None,
  "requested_until": "YYYY-MM-DD" | None,
  "summary_en": str,          # 2–3 short English lines for the chat
  "question": str | None,     # only for needs_reason
  "warnings": [str],          # English
  "next_step": str,           # one English sentence
}
```

Rules:
- Run `assess_extension` first. Not possible → `status "not_possible"`, no subject/body, `summary_en`
  = the explanation, `next_step` sensible (statutory: "File the Einspruch/Beschwerde within the period
  stated in the letter, or get advice from ÖH Beratung or the Arbeiterkammer."; passed: "The deadline
  has passed – contact the office today and get advice.").
- `still_missing` empty → `not_possible`, summary: nothing is missing, send the documents instead.
- `reason` missing or shorter than 15 characters after strip → `status "needs_reason"`,
  `question` = "Why do you need more time? For example: the bank statement is only issued on 05.01.
  A concrete reason makes approval more likely." No body.
- `requested_until` default: deadline + 14 days, moved to the next working day with
  `agent.letter_decoder.roll_to_working_day` (Sat, Sun, holidays, 24 Dec, Good Friday).
  If given: must be after the deadline, else treat as not given (use the default) and add a warning;
  if more than 30 days after the deadline, keep it but add a warning that a shorter extension is more
  likely to be approved.

## German text – exact

Subject (reference part only if a reference_number exists):
`GZ <reference_number> – Ansuchen um Fristerstreckung – <Vorname Nachname>, geb. <TT.MM.JJJJ>`
without reference: `Ansuchen um Fristerstreckung – <Vorname Nachname>, geb. <TT.MM.JJJJ>`

Body (`\n` line breaks; dates TT.MM.JJJJ; document names in German, joined with ", "):
```
Sehr geehrte Damen und Herren,

mit Ihrem Schreiben vom <letter_date> (GZ <reference_number>) wurde ich aufgefordert, bis <deadline> Unterlagen nachzureichen.
   (without letter_date: "mit Ihrem Schreiben" ; without reference: no "(GZ …)")
   (letter_type hearing_request: "…bis <deadline> eine Stellungnahme abzugeben." instead of "Unterlagen nachzureichen.")

Folgende Unterlagen übermittle ich Ihnen bereits heute: <sending_now>.
   (only if sending_now is non-empty)

Für folgende Unterlagen ersuche ich höflich um Erstreckung der Frist bis <requested_until>: <still_missing>.

Begründung: <reason>

Ich werde die fehlenden Unterlagen unverzüglich nach Erhalt übermitteln.

Für Rückfragen stehe ich Ihnen gerne zur Verfügung.

Mit freundlichen Grüßen
<Vorname Nachname>
```

German names: passport "Reisepass (Kopie)", residence_permit "Aufenthaltstitel (Kopie)", photo
"Lichtbild", meldezettel "Meldebestätigung", rental_contract "Mietvertrag", enrolment_confirmation
"Studienbestätigung", study_success "Studienerfolgsnachweis", financial_proof "Nachweis ausreichender
Unterhaltsmittel", health_insurance "Nachweis Krankenversicherung", other → "sonstige Unterlagen".

## Warnings (always, for status "ready")

1. `Send this before <deadline TT.MM.JJJJ>. The request does not stop the deadline – if MA 35 does not agree, it can decide after that date.`
   (use the authority name from the letter instead of "MA 35"; "the office" if none)
2. `There is no legal right to an extension; the office decides.`
3. If `sending_now` is empty: `Send every document you already have now – a request with nothing attached is weaker.`

## summary_en (status ready)

`I prepared a request to <authority> to extend the deadline from <deadline> to <requested_until> for: <English names>. Review it and send it yourself before <deadline>.`
English names: the doc type with "_" → " " (e.g. "financial proof").

## Tool

`TOOL_SCHEMA` (OpenAI-style function `draft_extension_request`; parameters `reason`, `requested_until`,
`letter_id`) and `run_tool(args, profile, letter, vault_doc_types, requested_types)`:
sending_now = requested types that are in the vault, still_missing = the rest; then
`draft_extension_request(...)`. The agent then saves `subject` + `body_de` with the existing
`draft_email` tool (Gmail draft – never sent).

## Agent behaviour (one line for the system prompt, added by Artem)

> If a deadline is 7 days away or less and documents are still missing or the pre-flight is red,
> offer a Fristerstreckung: ask the person for the concrete reason, then call draft_extension_request.
> Never offer it for appeal periods.
