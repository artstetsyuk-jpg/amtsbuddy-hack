"""Life-admin timeline: deadlines, renewal windows, expiries, and .ics export.

Deterministic. No AI calls and no network. Rules: docs/timeline_spec.md.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MELDE_URL = (
    "https://www.oesterreich.gv.at/de/lebenslagen/"
    "Ich-wohne-bald-in-einem-neuen-Zuhause/Melden.html"
)
EU_URL = "https://www.wien.gv.at/verwaltung/einwanderung/ewr/"
PERMIT_URL = (
    "https://www.oesterreich.gv.at/de/themen/menschen_aus_anderen_staaten/"
    "aufenthalt/3/2/1/Seite.120102"
)
PASSPORT_URL = "https://www.bmi.gv.at"
INSURANCE_URL = (
    "https://www.oesterreich.gv.at/themen/bildung_und_ausbildung/"
    "hochschulen/universitaet/4/1/Seite.160809.html"
)
UNIVERSITY_URL = (
    "https://www.oesterreich.gv.at/themen/bildung_und_ausbildung/"
    "hochschulen/universitaet/Seite.160400.html"
)
TAX_URL = (
    "https://www.oesterreich.gv.at/themen/arbeit_beruf_und_pension/"
    "arbeitnehmerveranlagung/Seite.340000.html"
)

# Kinds that only inform. They stay on the calendar but never become a next step,
# and they get no reminder.
_INFO_ONLY_SUFFIX = "_expires"

_STATUS_RANK = {"overdue": 0, "today": 1, "open": 2, "soon": 3, "later": 4}

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "build_timeline",
        "description": (
            "Build the life-admin timeline of deadlines, renewal windows and "
            "document expiries from the profile, vault and letters, and write "
            "an .ics calendar file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "today": {
                    "type": "string",
                    "description": "ISO date YYYY-MM-DD. Defaults to today in Europe/Vienna.",
                },
                "horizon_days": {
                    "type": "integer",
                    "description": "Drop events after today plus this many days. Default 400.",
                },
            },
            "required": [],
        },
    },
}


def _vienna_today() -> date:
    return datetime.now(ZoneInfo("Europe/Vienna")).date()


def _parse_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _add_months(day: date, months: int) -> date:
    """Same day-of-month, clamped to the last day when the target month is shorter."""
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return date(year, month, min(day.day, last.day))


def _citizenship(profile: dict) -> str:
    raw = str(profile.get("citizenship") or "").strip().lower()
    return raw.replace("-", "_").replace(" ", "_")


def _done(profile: dict) -> set[str]:
    return {str(item) for item in (profile.get("already_done") or [])}


def _info_only(kind: str) -> bool:
    return kind.endswith(_INFO_ONLY_SUFFIX) or kind == "permit_expires"


def _status(kind: str, when: date, today: date, renewal_deadline: date | None) -> str:
    if when == today:
        return "today"
    if when < today:
        # A renewal window that already opened stays actionable until the deadline.
        if (
            kind == "renewal_window_opens"
            and renewal_deadline is not None
            and renewal_deadline > today
        ):
            return "open"
        return "overdue"
    if (when - today).days <= 30:
        return "soon"
    return "later"


def _event(
    kind: str,
    when: date,
    title: str,
    action: str,
    source: str,
    today: date,
    renewal_deadline: date | None,
) -> dict:
    return {
        "id": f"{kind}:{when.isoformat()}",
        "date": when.isoformat(),
        "kind": kind,
        "title": title,
        "action": action,
        "status": _status(kind, when, today, renewal_deadline),
        "days_left": (when - today).days,
        "source_url": source,
    }


def _next_fee_dates(today: date, n: int = 2) -> list[date]:
    found: list[date] = []
    year = today.year
    while len(found) < n:
        for month in (3, 10):
            candidate = date(year, month, 31)
            if candidate >= today:
                found.append(candidate)
                if len(found) == n:
                    break
        year += 1
    return found


def _within_horizon(when: date, today: date, horizon_days: int) -> bool:
    return when <= today + timedelta(days=horizon_days)


def build_timeline(
    profile: dict,
    documents: list[dict] | None = None,
    letters: list[dict] | None = None,
    today: str | None = None,
    horizon_days: int = 400,
) -> list[dict]:
    today_date = _parse_date(today) or _vienna_today()
    citizenship = _citizenship(profile)
    done = _done(profile)
    move_in = _parse_date(profile.get("move_in"))
    permit = _parse_date(profile.get("permit_valid_until"))
    renewal_deadline = permit - timedelta(days=1) if permit else None
    events: list[dict] = []

    def add(kind: str, when: date, title: str, action: str, source: str) -> None:
        if not _within_horizon(when, today_date, horizon_days):
            return
        events.append(
            _event(kind, when, title, action, source, today_date, renewal_deadline)
        )

    if move_in and "meldezettel" not in done:
        add(
            "meldezettel_deadline",
            move_in + timedelta(days=3),
            "Register your address (Meldezettel)",
            "Register at any Magistratisches Bezirksamt with the signed Meldezettel and your passport.",
            MELDE_URL,
        )

    if citizenship == "eu" and move_in and "eu_registration" not in done:
        add(
            "eu_registration_deadline",
            _add_months(move_in, 4),
            "Apply for the registration certificate (Anmeldebescheinigung)",
            "Apply at MA 35 for the Anmeldebescheinigung within four months of moving to Vienna.",
            EU_URL,
        )

    if citizenship == "non_eu" and permit and renewal_deadline is not None:
        add(
            "renewal_window_opens",
            _add_months(permit, -3),
            "Residence permit renewal window opens",
            "From today you can file the renewal at MA 35 – earlier applications are not possible.",
            PERMIT_URL,
        )
        add(
            "renewal_deadline",
            renewal_deadline,
            "Last day to file the residence permit renewal",
            "File before your permit expires – after that it counts as a first application.",
            PERMIT_URL,
        )
        add(
            "permit_expires",
            permit,
            "Residence permit expires",
            "Your residence permit expires on this date.",
            PERMIT_URL,
        )

    for doc in documents or []:
        if not isinstance(doc, dict):
            continue
        valid = _parse_date(doc.get("valid_until"))
        if valid is None:
            continue
        doc_type = str(doc.get("doc_type") or "")
        if doc_type == "passport":
            add(
                "passport_expiry_warning",
                _add_months(valid, -6),
                "Passport expires in 6 months",
                "Renew your passport now – MA 35 may shorten the permit to the passport's validity.",
                PASSPORT_URL,
            )
            add(
                "passport_expires",
                valid,
                "Passport expires",
                "Your passport expires on this date.",
                PASSPORT_URL,
            )
        elif doc_type == "health_insurance":
            add(
                "insurance_ends",
                valid,
                "Health insurance ends",
                "Arrange new cover before this date – it is required for the residence permit.",
                INSURANCE_URL,
            )

    if profile.get("university"):
        for when in _next_fee_dates(today_date):
            add(
                "university_fee_deadline",
                when,
                "Pay the university fee (continue your studies)",
                "Pay by this date or your study is closed.",
                UNIVERSITY_URL,
            )

    tax_year = today_date.year
    filed_for = tax_year - 5
    add(
        "tax_return_last_chance",
        date(tax_year, 12, 31),
        f"Last day to file the tax return for {filed_for}",
        (
            f"If you worked in Austria in {filed_for}, file the Arbeitnehmerveranlagung "
            "on FinanzOnline – you may get money back."
        ),
        TAX_URL,
    )

    for letter in letters or []:
        if not isinstance(letter, dict):
            continue
        authority = str(letter.get("authority") or "").strip() or "Authority"
        reference = str(letter.get("reference_number") or "").strip()
        title = f"{authority}: deadline"
        if reference:
            title = f"{title} – {reference}"
        for deadline in letter.get("deadlines") or []:
            if not isinstance(deadline, dict):
                continue
            due = _parse_date(deadline.get("due_date"))
            if due is None:
                continue
            add(
                "letter_deadline",
                due,
                title,
                f"Act on the letter from {authority} by this date.",
                "",
            )

    events.sort(key=lambda item: (item["date"], item["kind"]))
    return events


def next_actions(events: list[dict], n: int = 3) -> list[dict]:
    actionable = [event for event in events if not _info_only(event["kind"]) and event.get("status") != "done"]
    actionable.sort(key=lambda event: (_STATUS_RANK.get(event["status"], 9), event["date"], event["kind"]))
    return actionable[:n]


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _ics_today(events: list[dict]) -> date:
    for event in events:
        when = _parse_date(event.get("date"))
        days = event.get("days_left")
        if when is not None and isinstance(days, int):
            return when - timedelta(days=days)
    return _vienna_today()


def to_ics(events: list[dict], calendar_name: str = "AmtsBuddy") -> str:
    stamp = _ics_today(events).strftime("%Y%m%d")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AmtsBuddy//Timeline//EN",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
    ]
    for event in events:
        if event.get("status") == "done":
            continue
        when = _parse_date(event["date"])
        if when is None:
            continue
        end = when + timedelta(days=1)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{event['id']}@amtsbuddy",
                f"DTSTAMP:{stamp}T000000Z",
                f"DTSTART;VALUE=DATE:{when.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{end.strftime('%Y%m%d')}",
                f"SUMMARY:{_ics_escape(event['title'])}",
                f"DESCRIPTION:{_ics_escape(event['action'] + ' Source: ' + event.get('source_url', ''))}",
            ]
        )
        if not _info_only(event["kind"]):
            lines.extend(
                [
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{_ics_escape(event['title'])}",
                    "TRIGGER:-P3D",
                    "END:VALARM",
                ]
            )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


def _status_words(event: dict) -> str:
    status = event.get("status")
    if status == "overdue":
        return "overdue"
    if status == "today":
        return "today"
    if status == "open":
        return "open now"
    return f"in {event['days_left']} days"


def summary_text(events: list[dict]) -> str:
    lines = ["Your next steps:"]
    for event in next_actions(events, 3):
        when = _parse_date(event["date"])
        shown = when.strftime("%d.%m.%Y") if when else event["date"]
        lines.append(f"• {shown} – {event['title']} ({_status_words(event)})")
    kept = sum(1 for event in events if event.get("status") != "done")
    lines.append(f"I added {kept} dates to your calendar file.")
    text = "\n".join(lines)
    if len(text) > 700:
        text = text[:697].rstrip() + "..."
    return text


def run_tool(
    args,
    profile,
    documents,
    letters,
    out_path: str = "output/amtsbuddy.ics",
) -> dict:
    args = args or {}
    horizon = args.get("horizon_days", 400)
    events = build_timeline(
        profile,
        documents,
        letters,
        today=args.get("today"),
        horizon_days=int(horizon) if horizon is not None else 400,
    )
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_ics(events), encoding="utf-8")
    return {
        "events": events,
        "next_actions": next_actions(events),
        "ics_path": str(path),
        "summary_text": summary_text(events),
    }


def _as_items(data, key: str) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        value = data.get(key)
        if isinstance(value, list):
            return value
    return []


def _read_json(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _first_name(profile: dict, folder: Path) -> str:
    for key in ("first_name", "given_name"):
        value = profile.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().split()[0]
    for key in ("name", "full_name"):
        value = profile.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().split()[0]
    parts = folder.name.split("_")
    if len(parts) >= 2 and parts[1].isalpha():
        return parts[1]
    return "timeline"


def _load_person(folder: Path) -> tuple[dict, list, list]:
    profile_path = folder / "profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    documents: list = []
    for name in ("vault.json", "documents.json"):
        data = _read_json(folder / name)
        if data is not None:
            documents = _as_items(data, "documents")
            break
    letters: list = []
    letters_data = _read_json(folder / "letters.json")
    if letters_data is not None:
        letters = _as_items(letters_data, "letters")
    return profile, documents, letters


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build an AmtsBuddy life-admin timeline")
    parser.add_argument("person", help="Path to a person folder with profile.json")
    parser.add_argument("--today", default=None, help="ISO date YYYY-MM-DD")
    args = parser.parse_args(argv)
    folder = Path(args.person)
    profile, documents, letters = _load_person(folder)
    events = build_timeline(profile, documents, letters, today=args.today)
    text = summary_text(events)
    first = _first_name(profile, folder)
    out = Path("output") / f"{first}.ics"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_ics(events), encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
