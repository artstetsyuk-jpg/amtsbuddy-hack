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
    if not chosen or not any(chosen in name or name in chosen for name in knowledge.POLICE_STATIONS):
        chosen = nearest_station(profile)
    if not chosen:
        return {
            "ok": False,
            "reply": "I don't know the nearest police station for this district. Name one of the 13 stations.",
        }
    if not any(chosen in name or name in chosen for name in knowledge.POLICE_STATIONS):
        return {"ok": False, "reply": f"{chosen} is not one of the 13 Vienna police stations."}
    url = start_url or _with_english(BOOKING_URL)
    keep_open = not headless and start_url is None
    return _run(profile, chosen, url, headless, keep_open)


def _with_english(url):
    if "locale=" in url:
        return url
    join = "&" if "?" in url else "?"
    return url + join + "locale=en"


def _run(profile, station, url, headless, keep_open):
    from playwright.sync_api import sync_playwright
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(headless=headless)
    if keep_open:
        _OPEN.append((playwright, browser))
    page = browser.new_page()
    page.set_default_timeout(20000)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if not _wait_for_form(page):
            return _layout(page, "the state dropdown")
        problem = _fill_form(page, profile, station)
        if problem:
            return problem
        show = page.get_by_role("button", name="Show available appointments")
        if show.count() != 1:
            return _layout(page, "the Show available appointments button")
        safe_click(show)
        try:
            page.wait_for_function(
                r"() => /\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}/.test(document.body.innerText)",
                timeout=8000,
            )
        except Exception:
            return _layout(page, "the list of appointments")
        slots = _earliest_page(page, station)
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
    if not _choose_state(page):
        return _layout(page, "the state dropdown")
    if not _choose_topic(page):
        return _layout(page, "the topic search")
    if not _choose_station(page, station):
        return _layout(page, f"the location field for {station}")
    if not _choose_people(page):
        return _layout(page, "the number of people")
    required = (
        ("nachname", "Last name", profile.get("last_name")),
        ("vorname", "First name", profile.get("first_name")),
        ("geburtsdatum", "date of birth", profile.get("date_of_birth")),
        ("telefonnummer", "phone", profile.get("phone")),
    )
    for prefix, label, value in required:
        if not _fill_id(page, prefix, value):
            return _layout(page, f"the {label} field")
    _fill_id(page, "email", profile.get("email"))
    show = page.get_by_role("button", name="Show available appointments")
    if show.count() != 1:
        return _layout(page, "the Show available appointments button")
    try:
        page.wait_for_function(
            """() => {
              const button = [...document.querySelectorAll('button')]
                .find(el => (el.innerText || '').trim() === 'Show available appointments');
              return button && !button.disabled;
            }""",
            timeout=4000,
        )
    except Exception:
        return _layout(page, "the Show available appointments button")
    return None


def _wait_for_form(page):
    """The appointment form is drawn after the first HTML arrives."""
    try:
        page.wait_for_function(
            """() => [...document.querySelectorAll('select')].some(select =>
              [...select.options].some(option => (option.text || '').trim() === 'Wien')
            )""",
            timeout=20000,
        )
    except Exception:
        return False
    return True


def _choose_state(page):
    selects = page.locator("select")
    for index in range(selects.count()):
        field = selects.nth(index)
        if not field.is_visible():
            continue
        options = [text.strip() for text in field.locator("option").all_inner_texts()]
        if "Wien" in options:
            field.select_option(label="Wien")
            return True
    return False


def _choose_topic(page):
    box = page.locator("input.schlagwortinput:not(.tt-hint):visible")
    if box.count() == 0:
        box = page.locator("input[type='text']:visible:not([readonly])")
    try:
        box.first.wait_for(state="visible", timeout=8000)
        box.first.fill("ID Austria")
    except Exception:
        return False
    hit = page.get_by_text("ID Austria – Registration", exact=True)
    try:
        hit.wait_for(state="visible", timeout=4000)
    except Exception:
        return False
    if hit.count() != 1:
        return False
    safe_click(hit)
    return True


def _choose_station(page, station):
    if _type_station(page, station):
        return True
    try:
        page.wait_for_function(
            """(station) => [...document.querySelectorAll('select')].some(select =>
              select.offsetParent && [...select.options].some(option => option.text.includes(station))
            )""",
            arg=station,
            timeout=4000,
        )
    except Exception:
        return False
    chosen = None
    label = None
    selects = page.locator("select")
    for index in range(selects.count()):
        field = selects.nth(index)
        if not field.is_visible():
            continue
        options = [text.strip() for text in field.locator("option").all_inner_texts()]
        hits = [text for text in options if station in text]
        if len(hits) > 1:
            return False
        if len(hits) == 1:
            if chosen is not None:
                return False
            chosen = field
            label = hits[0]
    if chosen is None:
        return False
    chosen.select_option(label=label)
    return True


def _type_station(page, station):
    """The live location field is an autocomplete, like the topic search."""
    box = page.locator(
        "input[type='text']:visible:not([readonly]):not(.tt-hint):not(.schlagwortinput)"
    )
    try:
        box.first.wait_for(state="visible", timeout=6000)
    except Exception:
        return False
    if box.count() < 1:
        return False
    box.last.fill(station)
    label = "Landespolizeidirektion Wien Polizeikommissariat " + station
    hit = page.get_by_text(label, exact=False)
    try:
        hit.first.wait_for(state="visible", timeout=8000)
    except Exception:
        return False
    safe_click(hit.first)
    return True


def _choose_people(page):
    try:
        page.wait_for_function(
            """() => [...document.querySelectorAll('select')].some(select => {
              if (!select.offsetParent) return false;
              const options = [...select.options].map(option => option.text.trim());
              return options.includes('1') && options.includes('2');
            })""",
            timeout=4000,
        )
    except Exception:
        return False
    selects = page.locator("select")
    for index in range(selects.count()):
        field = selects.nth(index)
        if not field.is_visible():
            continue
        options = [text.strip() for text in field.locator("option").all_inner_texts()]
        if "1" in options and "2" in options and "Wien" not in options:
            field.select_option(label="1")
            return True
    return False


def _fill_id(page, prefix, value):
    if not value:
        return False
    fields = page.locator(f"input[id^='{prefix}']:not([aria-hidden='true'])")
    try:
        fields.first.wait_for(state="visible", timeout=4000)
    except Exception:
        return False
    visible = []
    for index in range(fields.count()):
        field = fields.nth(index)
        if field.is_visible():
            visible.append(field)
    if len(visible) != 1:
        return False
    visible[0].fill(str(value))
    visible[0].press("Tab")
    return True


def _slot_key(slot):
    return datetime.strptime(slot["date"] + " " + slot["time"], "%d.%m.%Y %H:%M")


def _earliest_page(page, station):
    slots = _read_slots(page, station)
    for _ in range(24):
        previous = page.get_by_role("button", name="Show previous dates")
        if previous.count() != 1 or not previous.is_enabled() or not slots:
            break
        before = _slot_key(slots[0])
        safe_click(previous)
        page.wait_for_timeout(300)
        updated = _read_slots(page, station)
        if not updated or _slot_key(updated[0]) >= before:
            break
        slots = updated
    return slots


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
