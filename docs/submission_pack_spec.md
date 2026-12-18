# Submission Pack – spec for `agent/submission_pack.py`

One ready-to-send PDF for an Austrian authority (MA 35 first), built from the vault.
The person attaches it to the email draft or prints it for the appointment.
Deterministic: **no AI calls, no network.** Tests: `tests/test_submission_pack.py`.

## Public API

```python
build_submission_pack(
    profile: dict,                 # demo_people/*/profile.json format (see below)
    documents: list[dict],         # [{"doc_type", "file", "title"?, "valid_until"?}]
    purpose: str,                  # e.g. "Nachreichung von Unterlagen"
    reference_number: str | None = None,
    authority: str = "MA 35",
    requested_types: list[str] | None = None,
    letter_date: str | None = None,        # "YYYY-MM-DD" or "TT.MM.JJJJ"
    preflight_result: dict | None = None,  # output of agent.preflight.run_preflight, if available
    out_dir: str = "output",
    today: str | None = None,              # "YYYY-MM-DD", default: today in Europe/Vienna
) -> dict
```

Profile fields used: `first_name`, `last_name`, `date_of_birth` (TT.MM.JJJJ or YYYY-MM-DD),
`nationality`, `address_street`, `address_zip`, optional `email`, `phone`.
Missing fields are simply left out – never crash, never invent.

Returns:

```python
{
  "pdf_path": str,
  "page_count": int,
  "file_size_kb": int,
  "attached": [{"nr": 1, "doc_type": "study_success", "name_de": "...", "pages": "3-4"}],
  "not_attached": ["financial_proof"],    # requested but not in the vault
  "warnings": [str],                      # from preflight red/yellow, unreadable files, etc.
  "summary_text": str,                    # English, <= 600 chars, max one emoji
}
```

Also: `TOOL_SCHEMA` (OpenAI-style, name `build_submission_pack`, parameters `purpose`,
`reference_number`, `authority`, `requested_types`, `letter_date`),
`run_tool(args, profile, documents, preflight_result=None)`,
`load_demo_person(folder) -> (profile, documents)` and a CLI (see below).

## Page order

1. **Cover sheet** (page 1)
2. **Beilagenverzeichnis** (page 2)
3. **Documents**, each starting with a one-page separator "Beilage n: <name_de>"
4. **Interner Hinweis – nicht einreichen** (last page, only if `preflight_result["status"]` is `"red"` or `"yellow"`)

`page_count` = 2 + sum(1 separator + document pages) (+1 internal note).

### 1. Cover sheet – exact German text

```
<Vorname Nachname>
<address_street>
<address_zip> Wien
<email>        (only if present)
<phone>        (only if present)

An
Magistrat der Stadt Wien
Magistratsabteilung 35 – Einwanderung und Staatsbürgerschaft
                                   (for authority "MA 35"; otherwise just the authority string)

                                                     Wien, <today TT.MM.JJJJ>

GZ: <reference_number>             (only if given – NEVER invent one)
Betreff: <purpose> – <Vorname Nachname>, geb. <TT.MM.JJJJ>

Sehr geehrte Damen und Herren,

bezugnehmend auf Ihr Schreiben vom <letter_date TT.MM.JJJJ> übermittle ich Ihnen
anbei die angeforderten Unterlagen.
   (without letter_date: "anbei übermittle ich Ihnen die folgenden Unterlagen.")

Eine Aufstellung der Beilagen finden Sie auf der folgenden Seite.
   (if not_attached is non-empty, add:)
Die noch fehlenden Unterlagen werde ich umgehend nachreichen.

Für Rückfragen stehe ich Ihnen gerne zur Verfügung.

Mit freundlichen Grüßen

<Vorname Nachname>
Staatsangehörigkeit: <nationality>
```

No warnings, no preflight content, no English on the cover.

### 2. Beilagenverzeichnis

Title "Beilagenverzeichnis". Table: `Nr.` | `Unterlage` | `Seiten` | `Gültig bis`
(`Seiten` = page range in the final pack, e.g. `3–4`; `Gültig bis` as TT.MM.JJJJ or empty).

If `not_attached` is non-empty, below the table:
`Noch nicht beigelegt – wird nachgereicht:` and one line per missing document (German name).

### 3. Documents

Order: `requested_types` first (in that order), then the fixed order
`passport, residence_permit, photo, meldezettel, rental_contract, enrolment_confirmation,
study_success, financial_proof, health_insurance, translation, other`.
A requested type is attached only if it is in the vault.
If `requested_types` is given, only those types are attached (plus nothing else).

- PDF → merged page by page (pypdf).
- JPG/PNG → EXIF auto-rotate (`PIL.ImageOps.exif_transpose`), RGB, placed on one A4 page,
  scaled to fit inside 15 mm margins, aspect ratio kept, JPEG quality ~80.
- A file that cannot be read → skipped, added to `warnings`, listed in `not_attached`.

German names (`name_de`):

| doc_type | name_de |
|---|---|
| passport | Reisepass (Kopie) |
| residence_permit | Aufenthaltstitel (Kopie) |
| photo | Lichtbild 35 × 45 mm |
| meldezettel | Meldebestätigung |
| rental_contract | Mietvertrag |
| enrolment_confirmation | Studienbestätigung / Inskriptionsbestätigung |
| study_success | Studienerfolgsnachweis |
| financial_proof | Nachweis ausreichender Unterhaltsmittel |
| health_insurance | Nachweis Krankenversicherung |
| translation | Beglaubigte Übersetzung |
| other | the document's `title`, else "Sonstige Unterlage" |

### 4. Footer stamp

Every page **except the cover** gets a footer (8 pt, bottom centre, 8 mm from the edge):

`<Nachname> <Vorname> · GZ <reference_number> · Seite <x>/<total>`
(without reference_number: `<Nachname> <Vorname> · Seite <x>/<total>`)

Stamp by overlaying a one-line PDF generated with fpdf2 onto each page (`page.merge_page`),
so the original documents stay untouched. `x` counts from 1 = cover.

### 5. Internal note (only red/yellow preflight)

Last page, title `Interner Hinweis – nicht einreichen`, then the preflight `status` and up to
5 problems (`preflight_result["checks"]` with status fail/missing/warn: `title` – `detail`).
Also copy those problems into `warnings`.

## Fonts

Use `assets/fonts/DejaVuSans.ttf` and `assets/fonts/DejaVuSans-Bold.ttf` with fpdf2
(`pdf.add_font("DejaVu", "", path)`), so ä ö ü ß – · × render correctly. Never crash on umlauts.

## File name

`<out_dir>/Beilagen_<Nachname>_<slug>_<YYYY-MM-DD>.pdf`
slug = reference_number with `/` replaced by `-`, or a slug of `purpose` if no reference.
Only letters, digits, `_` and `-` (umlauts transliterated: ä→ae, ö→oe, ü→ue, ß→ss).
Create `out_dir` if missing. `output/` is git-ignored.

## summary_text (English)

`Your submission pack is ready: <n> pages, <k> documents attached.`
+ if missing: ` Still missing: <English doc names>.`
+ ` Attach it to the email draft or print it for your appointment.`
+ if warnings from preflight: ` Check the internal note on the last page first.`
Max one emoji. ≤ 600 characters.

## Demo loader and CLI

`load_demo_person(folder)`: reads `profile.json` and every file in `already_in_vault/` and
`send_during_demo/`; `doc_type` = file stem (`passport_photo` → `photo`).

```
python -m agent.submission_pack demo_people/1_Olena_nonEU_student \
  --ref MA35-9/2814467-2026 --purpose "Nachreichung von Unterlagen" --letter-date 2026-12-04 \
  --requested study_success,enrolment_confirmation,financial_proof --preview
```
prints `summary_text` and the path; `--preview` also renders page 1 and 2 to
`output/preview_cover.png` and `output/preview_index.png` with pypdfium2.

## Hooking into the agent (one change in agent/tools.py, done by Artem)

```python
from agent import submission_pack
TOOLS.append(submission_pack.TOOL_SCHEMA)
# in run_tool:
if name == "build_submission_pack":
    docs = [{**d, "doc_type": d.get("type"), "file": d.get("file_path")} for d in storage.list_documents()]
    return submission_pack.run_tool(args, storage.get_profile(), docs)
```
