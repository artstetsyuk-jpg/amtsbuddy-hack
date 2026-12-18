"""Prepare an ID Austria appointment. Never presses Book."""

import re
from datetime import datetime

from agent import knowledge
from agent import storage

BOOKING_URL = knowledge.BMI_BOOKING
_OPEN = []


class BookingClickBlocked(Exception):
    """The person has to press Book themselves."""


def safe_click(locator):
    text = locator.inner_text() or ""
    if "buchen" in text.lower() or "Book" in text:
        raise BookingClickBlocked(
            "Refusing to press a Book button. The person does that themselves."
        )
    locator.click()


def nearest_station(profile):
    """Only a nearest station we already recorded. 1220 is Floridsdorf."""
    district = knowledge.district_from_zip(profile.get("address_zip"))
    if district == 22:
        return "Floridsdorf"
    return None


def find_appointment(person_id, station=None, start_url=None, headless=False):
    profile = storage.get_profile()
    if not profile.get("last_name"):
        return {"ok": False, "reply": "There is no person profile to book for."}
    stored_id = profile.get("id")
    if stored_id and person_id and stored_id != person_id:
        return {"ok": False, "reply": "That person_id does not match the profile."}
    chosen = station or nearest_station(profile)
    if not chosen:
        return {
            "ok": False,
            "reply": "I don't know the nearest police station for this district. Name one of the 13 stations.",
        }
    if not any(chosen in name or name in chosen for name in knowledge.POLICE_STATIONS):
        return {"ok": False, "reply": f"{chosen} is not one of the 13 Vienna police stations."}
    url = start_url or BOOKING_URL
    keep_open = not headless and start_url is None
    return _run(profile, chosen, url, headless, keep_open)


def _run(profile, station, url, headless, keep_open):
    from playwright.sync_api import sync_playwright
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(headless=headless)
    if keep_open:
        _OPEN.append((playwright, browser))
    page = browser.new_page()
    try:
        page.goto(url)
        problem = _fill_form(page, profile, station)
        if problem:
            return problem
        show = page.get_by_role("button", name="Show available appointments")
        if show.count() != 1:
            return _layout(page, "the Show available appointments button")
        safe_click(show)
        slots = _read_slots(page, station)
        if not slots:
            return _layout(page, "the list of appointments")
        earliest = slots[:3]
        _highlight(page, earliest[0])
        _save_step(earliest, station)
        first = earliest[0]
        reply = (
            f"Your earliest slot is {first['date']} {first['time']} at {first['station']}. "
            "The window is open. Check your details and press 'Book appointment' yourself within 10 minutes."
        )
        return {
            "ok": True,
            "slots": earliest,
            "station": station,
            "reply": reply,
            "book_clicked": bool(page.evaluate("() => window.booked")),
            "highlighted": page.evaluate("() => !!document.querySelector(\"button[style*='red']\")"),
        }
    finally:
        if not keep_open:
            browser.close()
            playwright.stop()


def _fill_form(page, profile, station):
    if not _select_label(page, "State", "Wien"):
        return _layout(page, "the State field")
    if not _select_label(page, "Topic", "ID Austria – Registration"):
        return _layout(page, "the Topic field")
    if not _select_containing(page, "Location", station):
        return _layout(page, f"the Location field for {station}")
    if not _select_label(page, "Number of people", "1"):
        return _layout(page, "the number of people")
    required = {
        "Last name": profile.get("last_name"),
        "First name": profile.get("first_name"),
        "Date of birth": profile.get("date_of_birth"),
        "Phone": profile.get("phone"),
    }
    for label, value in required.items():
        field = page.get_by_label(label)
        if field.count() != 1 or not value:
            return _layout(page, f"the {label} field")
        field.fill(str(value))
    _fill_optional(page, "Email", profile.get("email"))
    address = ", ".join(
        part for part in (profile.get("address_street"), profile.get("address_zip")) if part
    )
    _fill_optional(page, "Address", address)
    return None


def _select_label(page, label, option):
    field = page.get_by_label(label)
    if field.count() != 1:
        return False
    try:
        field.select_option(label=option)
    except Exception:
        return False
    return True


def _select_containing(page, label, station):
    field = page.get_by_label(label)
    if field.count() != 1:
        return False
    options = field.locator("option").all_inner_texts()
    matches = [text for text in options if station in text]
    if len(matches) != 1:
        return False
    field.select_option(label=matches[0])
    return True


def _fill_optional(page, label, value):
    if not value:
        return
    field = page.get_by_label(label)
    if field.count() == 1:
        field.fill(str(value))


def _read_slots(page, station):
    found = []
    rows = page.locator("table tr")
    for index in range(rows.count()):
        text = rows.nth(index).inner_text()
        match = re.search(r"(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2})", text)
        if not match:
            continue
        found.append({"date": match.group(1), "time": match.group(2), "station": station})
    found.sort(key=lambda slot: datetime.strptime(slot["date"] + " " + slot["time"], "%d.%m.%Y %H:%M"))
    return found


def _highlight(page, slot):
    rows = page.locator("table tr")
    for index in range(rows.count()):
        text = rows.nth(index).inner_text()
        if slot["date"] in text and slot["time"] in text:
            button = rows.nth(index).get_by_role("button")
            button.evaluate("el => { el.style.border = '4px solid red'; }")
            return


def _save_step(slots, station):
    profile = storage.get_profile()
    with storage.edit_plan() as plan:
        step = None
        for item in plan.setdefault("steps", []):
            if item.get("id") == "id_austria":
                step = item
                break
        if step is None:
            step = knowledge.make_step("id_austria", profile)
            plan["steps"].append(step)
        step["title"] = "ID Austria registration"
        step["slots"] = slots
        step["station"] = station
        step["earliest"] = slots[0]
        knowledge.apply_auto_rules(plan)
        step["status"] = "slot_found"


def _layout(page, missing):
    seen = " ".join((page.inner_text("body") or "").split())
    return {
        "ok": False,
        "reply": f"The page layout is different from what I expected. I could not find {missing}. I saw: {seen[:400]}",
    }
