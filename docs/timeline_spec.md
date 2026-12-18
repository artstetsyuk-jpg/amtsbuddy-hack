# Life-admin timeline – spec for `agent/timeline.py`

The agent looks ahead: from the profile, the vault and the letters it builds the person's year of
paperwork – every deadline, every window that opens, every document that expires – and exports it to
the phone calendar (.ics). Deterministic: **no AI calls, no network.** Tests: `tests/test_timeline.py`.

## Public API

```python
build_timeline(profile: dict, documents: list[dict] | None = None, letters: list[dict] | None = None,
               today: str | None = None, horizon_days: int = 400) -> list[dict]
```
- `profile`: demo_people profile.json format. Dates may be `TT.MM.JJJJ` or ISO; empty string = none.
  Uses `citizenship` ("eu"/"non_eu"), `move_in`, `permit_valid_until`, `already_done` (list),
  `university`.
- `documents`: `[{"doc_type", "valid_until"?}]` (ISO or TT.MM.JJJJ).
- `letters`: decoded letters `[{"authority", "letter_type", "deadlines": [{"due_date", ...}], "reference_number"?}]`
  (the Letter Decoder's output).
- `today`: ISO, default today in Europe/Vienna. Events after `today + horizon_days` are dropped.

Each event:
```python
{"id": str,            # stable: "<kind>:<date>" (e.g. "renewal_deadline:2027-03-14")
 "date": "YYYY-MM-DD",
 "kind": str,          # see rules
 "title": str,         # short English, e.g. "Residence permit renewal window opens"
 "action": str,        # one concrete English sentence
 "status": "overdue" | "today" | "soon" | "open" | "later" | "done",
 "days_left": int,     # date - today (negative if past)
 "source_url": str}
```
Sorted by date, then kind. Status: `today` if date == today; `overdue` if before today (except
windows, see below); `soon` if 1–30 days ahead; `later` otherwise. A step listed in
`already_done` produces no event.

### Rules

| kind | When | Date | Title / action | Source |
|---|---|---|---|---|
| `meldezettel_deadline` | `meldezettel` not in already_done and move_in set | move_in + 3 days | "Register your address (Meldezettel)" / "Register at any Magistratisches Bezirksamt with the signed Meldezettel and your passport." | https://www.oesterreich.gv.at/de/lebenslagen/Ich-wohne-bald-in-einem-neuen-Zuhause/Melden.html |
| `eu_registration_deadline` | citizenship eu, `eu_registration` not in already_done, move_in set | move_in + 4 months (same day number; if the month is shorter, last day of that month) | "Apply for the registration certificate (Anmeldebescheinigung)" | https://www.wien.gv.at/verwaltung/einwanderung/ewr/ |
| `renewal_window_opens` | citizenship non_eu and permit_valid_until set | permit_valid_until − 3 months (same rule for short months) | "Residence permit renewal window opens" / "From today you can file the renewal at MA 35 – earlier applications are not possible." | https://www.oesterreich.gv.at/de/themen/menschen_aus_anderen_staaten/aufenthalt/3/2/1/Seite.120102 |
| `renewal_deadline` | same | permit_valid_until − 1 day | "Last day to file the residence permit renewal" / "File before your permit expires – after that it counts as a first application." | same |
| `permit_expires` | same | permit_valid_until | "Residence permit expires" | same |
| `passport_expiry_warning` | a passport document with valid_until | valid_until − 6 months | "Passport expires in 6 months" / "Renew your passport now – MA 35 may shorten the permit to the passport's validity." | https://www.bmi.gv.at |
| `passport_expires` | same | valid_until | "Passport expires" | same |
| `insurance_ends` | a health_insurance document with valid_until | valid_until | "Health insurance ends" / "Arrange new cover before this date – it is required for the residence permit." | https://www.oesterreich.gv.at/themen/bildung_und_ausbildung/hochschulen/universitaet/4/1/Seite.160809.html |
| `university_fee_deadline` | `university` set | the next two of 31 March / 31 October on or after today | "Pay the university fee (continue your studies)" / "Pay by this date or your study is closed." | https://www.oesterreich.gv.at/themen/bildung_und_ausbildung/hochschulen/universitaet/Seite.160400.html |
| `tax_return_last_chance` | always | 31 December of the current year | "Last day to file the tax return for <current year − 5>" / "If you worked in Austria in <year − 5>, file the Arbeitnehmerveranlagung on FinanzOnline – you may get money back." | https://www.oesterreich.gv.at/themen/arbeit_beruf_und_pension/arbeitnehmerveranlagung/Seite.340000.html |
| `letter_deadline` | each deadline with a due_date in `letters` | due_date | "<authority>: deadline" (+ " – <reference_number>" if any) / "Act on the letter from <authority> by this date." | "" |

**Windows:** `renewal_window_opens` in the past while `renewal_deadline` is still ahead → status
`open` (not overdue), `days_left` negative, title unchanged.

## Other functions

```python
next_actions(events: list[dict], n: int = 3) -> list[dict]
```
The n most pressing events: first `overdue`, then `today`, `open`, `soon`, then `later`; within a
group by date. Events with kind ending in `_expires` or `permit_expires` are info only – never in
next_actions.

```python
to_ics(events: list[dict], calendar_name: str = "AmtsBuddy") -> str
```
iCalendar 2.0 text, lines joined with `\r\n`:
`BEGIN:VCALENDAR`, `VERSION:2.0`, `PRODID:-//AmtsBuddy//Timeline//EN`, `X-WR-CALNAME:<calendar_name>`,
then one `VEVENT` per event: `UID:<id>@amtsbuddy`, `DTSTAMP:<today>T000000Z`,
`DTSTART;VALUE=DATE:<YYYYMMDD>`, `DTEND;VALUE=DATE:<date + 1 day>`, `SUMMARY:<title>`,
`DESCRIPTION:<action> Source: <source_url>` (escape `,` `;` `\` and newlines per RFC 5545),
and for every event that is not info-only a reminder 3 days before:
`BEGIN:VALARM`, `ACTION:DISPLAY`, `DESCRIPTION:<title>`, `TRIGGER:-P3D`, `END:VALARM`.
Ends with `END:VCALENDAR`. Skip events with status `done`.

```python
summary_text(events: list[dict]) -> str
```
English, Telegram-friendly, ≤ 700 chars, max one emoji: "Your next steps:" + the 3 next_actions as
"• <DD.MM.YYYY> – <title> (<status words>)" where status words are "overdue", "today",
"open now", "in <n> days". Then "I added <k> dates to your calendar file."

Also: `TOOL_SCHEMA` (OpenAI-style function `build_timeline`, no required parameters) and
`run_tool(args, profile, documents, letters, out_path="output/amtsbuddy.ics")` → writes the .ics
file and returns `{"events": [...], "next_actions": [...], "ics_path": str, "summary_text": str}`.

CLI: `python -m agent.timeline demo_people/1_Olena_nonEU_student [--today 2026-12-18]` → prints
summary_text and writes `output/<first_name>.ics`.
