"""ID Austria booking prep against a local page. No network."""

import pytest
pytest.importorskip("playwright")

import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import booking
from agent import config
from agent import storage

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "id_austria_booking.html"


class _Locator:
    def __init__(self, text):
        self.text = text
        self.clicked = False

    def inner_text(self):
        return self.text

    def click(self):
        self.clicked = True


def _temporary_data():
    folder = tempfile.TemporaryDirectory()
    previous = config.DATA_DIR
    config.DATA_DIR = Path(folder.name)
    return folder, previous


def _restore(folder, previous):
    config.DATA_DIR = previous
    folder.cleanup()


def test_book_button_cannot_be_clicked():
    book = _Locator("Book appointment")
    try:
        booking.safe_click(book)
        raise AssertionError("Book was clicked")
    except booking.BookingClickBlocked:
        pass
    assert book.clicked is False
    german = _Locator("Termin buchen")
    try:
        booking.safe_click(german)
        raise AssertionError("buchen was clicked")
    except booking.BookingClickBlocked:
        pass
    assert german.clicked is False
    show = _Locator("Show available appointments")
    booking.safe_click(show)
    assert show.clicked is True


def test_fixture_picks_earliest_and_does_not_book():
    folder, previous = _temporary_data()
    try:
        storage.save_profile({
            "id": "olena",
            "first_name": "Olena",
            "last_name": "Kovalenko",
            "date_of_birth": "14.03.2004",
            "phone": "+43 660 0000001",
            "email": "olena.kovalenko.demo@example.com",
            "address_street": "Seestadtstraße 27/3/12",
            "address_zip": "1220",
        })
        result = booking.find_appointment(
            "olena",
            start_url=FIXTURE.as_uri(),
            headless=True,
        )
        assert result["ok"] is True
        assert result["book_clicked"] is False
        assert result["highlighted"] is True
        assert result["slots"][0] == {
            "date": "18.05.2027",
            "time": "11:45",
            "station": "Floridsdorf",
        }
        assert len(result["slots"]) == 3
        assert result["slots"][1] == {
            "date": "25.05.2027",
            "time": "08:15",
            "station": "Floridsdorf",
        }
        assert result["slots"][2]["time"] == "08:30"
        assert "press 'Book appointment' yourself" in result["reply"]
        step = next(item for item in storage.get_plan()["steps"] if item["id"] == "id_austria")
        assert step["title"] == "ID Austria registration"
        assert step["status"] == "slot_found"
        assert step["earliest"]["time"] == "11:45"
        source = Path(booking.__file__).read_text(encoding="utf-8")
        assert source.count(".click(") == 1
    finally:
        _restore(folder, previous)


if __name__ == "__main__":
    test_book_button_cannot_be_clicked()
    test_fixture_picks_earliest_and_does_not_book()
    print("OK: earliest slot highlighted, Book was not clicked")
