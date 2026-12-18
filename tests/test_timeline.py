"""Tests for agent/timeline.py (spec: docs/timeline_spec.md). No network."""

import json
from pathlib import Path

from agent import timeline as tl

TODAY = "2026-12-18"
ROOT = Path(__file__).resolve().parent.parent / "demo_people"


def _profile(name):
    folder = {"olena": "1_Olena_nonEU_student", "lukas": "2_Lukas_EU_student", "priya": "3_Priya_just_arrived"}[name]
    return json.loads((ROOT / folder / "profile.json").read_text(encoding="utf-8"))


def _by_kind(events):
    out = {}
    for e in events:
        out.setdefault(e["kind"], []).append(e)
    return out


def test_olena_renewal_window_is_open_now():
    events = _by_kind(tl.build_timeline(_profile("olena"), today=TODAY))
    window = events["renewal_window_opens"][0]
    assert window["date"] == "2026-12-15" and window["status"] == "open"
    deadline = events["renewal_deadline"][0]
    assert deadline["date"] == "2027-03-14" and deadline["status"] == "later"
    assert events["permit_expires"][0]["date"] == "2027-03-15"


def test_already_done_steps_are_skipped():
    events = _by_kind(tl.build_timeline(_profile("olena"), today=TODAY))
    assert "meldezettel_deadline" not in events


def test_priya_must_register_today():
    events = _by_kind(tl.build_timeline(_profile("priya"), today=TODAY))
    melde = events["meldezettel_deadline"][0]
    assert melde["date"] == "2026-12-18" and melde["status"] == "today"


def test_lukas_eu_registration_four_months():
    events = _by_kind(tl.build_timeline(_profile("lukas"), today=TODAY))
    eu = events["eu_registration_deadline"][0]
    assert eu["date"] == "2027-02-01" and eu["status"] == "later"
    assert "renewal_deadline" not in events  # EU citizens never get permit renewal events


def test_month_end_clamping():
    profile = {"citizenship": "eu", "move_in": "31.10.2026", "already_done": []}
    eu = _by_kind(tl.build_timeline(profile, today="2026-11-01"))["eu_registration_deadline"][0]
    assert eu["date"] == "2027-02-28"


def test_documents_create_passport_and_insurance_events():
    docs = [{"doc_type": "passport", "valid_until": "2027-09-30"},
            {"doc_type": "health_insurance", "valid_until": "30.06.2027"}]
    events = _by_kind(tl.build_timeline(_profile("olena"), docs, today=TODAY))
    assert events["passport_expiry_warning"][0]["date"] == "2027-03-30"
    assert events["passport_expires"][0]["date"] == "2027-09-30"
    assert events["insurance_ends"][0]["date"] == "2027-06-30"


def test_university_and_tax_deadlines():
    events = _by_kind(tl.build_timeline(_profile("olena"), today=TODAY))
    assert [e["date"] for e in events["university_fee_deadline"]] == ["2027-03-31", "2027-10-31"]
    tax = events["tax_return_last_chance"][0]
    assert tax["date"] == "2026-12-31" and "2021" in tax["title"] and tax["status"] == "soon"


def test_letter_deadlines_included():
    letters = [{"authority": "MA 35", "letter_type": "request_documents",
                "reference_number": "MA35-9/2814467-2026",
                "deadlines": [{"due_date": "2026-12-22"}, {"due_date": None}]}]
    events = _by_kind(tl.build_timeline(_profile("olena"), letters=letters, today=TODAY))
    letter = events["letter_deadline"]
    assert len(letter) == 1 and letter[0]["date"] == "2026-12-22" and letter[0]["days_left"] == 4
    assert "MA35-9/2814467-2026" in letter[0]["title"]


def test_events_sorted_and_have_sources():
    events = tl.build_timeline(_profile("olena"), today=TODAY)
    dates = [e["date"] for e in events]
    assert dates == sorted(dates)
    assert all(e["source_url"].startswith("https://") for e in events if e["kind"] != "letter_deadline")
    assert len({e["id"] for e in events}) == len(events)


def test_next_actions_order_and_no_info_events():
    letters = [{"authority": "MA 35", "letter_type": "request_documents", "deadlines": [{"due_date": "2026-12-22"}]}]
    actions = tl.next_actions(tl.build_timeline(_profile("olena"), letters=letters, today=TODAY), n=3)
    assert [a["kind"] for a in actions][0] == "renewal_window_opens"  # open window first
    assert all(not a["kind"].endswith("expires") for a in actions)
    assert len(actions) == 3


def test_ics_export():
    events = tl.build_timeline(_profile("olena"), today=TODAY)
    ics = tl.to_ics(events, "Olena – AmtsBuddy")
    lines = ics.split("\r\n")
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1].strip() == "END:VCALENDAR"
    assert ics.count("BEGIN:VEVENT") == len(events)
    assert "DTSTART;VALUE=DATE:20270314" in ics
    assert "TRIGGER:-P3D" in ics
    assert "UID:renewal_deadline:2027-03-14@amtsbuddy" in ics
    # info-only events get no alarm
    expires_block = ics.split("UID:permit_expires:2027-03-15@amtsbuddy")[1].split("END:VEVENT")[0]
    assert "VALARM" not in expires_block


def test_summary_text():
    events = tl.build_timeline(_profile("priya"), today=TODAY)
    text = tl.summary_text(events)
    assert text.startswith("Your next steps:") and "today" in text and len(text) <= 700
    assert "calendar file" in text


def test_tool_writes_ics(tmp_path):
    out = tmp_path / "olena.ics"
    result = tl.run_tool({}, _profile("olena"), [], [], out_path=str(out))
    assert out.exists() and result["ics_path"] == str(out)
    assert tl.TOOL_SCHEMA["function"]["name"] == "build_timeline"
