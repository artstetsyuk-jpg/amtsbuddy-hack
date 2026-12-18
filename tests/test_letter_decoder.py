"""Letter decoder: fixed dates, no network."""

from agent.amtsdeutsch_terms import TERMS
from agent.letter_decoder import decode_letter

TODAY = "2026-12-18"
REQUIRED_TERMS = [
    "Nachreichung", "Frist", "Fristverlängerung", "Bescheid", "Strafverfügung",
    "Anonymverfügung", "Organmandat", "Mahnung", "Zahlungserinnerung", "Ladung",
    "Aufforderung", "Ersuchen", "Geschäftszahl", "Aktenzahl", "Antrag",
    "Erstantrag", "Verlängerungsantrag", "Zweckänderung", "Aufenthaltsbewilligung",
    "Aufenthaltstitel", "Niederlassungsbewilligung", "Rot-Weiß-Rot-Karte",
    "Meldezettel", "Meldebestätigung", "Hauptwohnsitz", "Nebenwohnsitz",
    "Abmeldung", "Anmeldebescheinigung", "Unterhaltsmittel",
    "ausreichende Unterhaltsmittel", "Krankenversicherungsschutz",
    "Selbstversicherung", "Studienerfolgsnachweis", "Studienzeitbestätigung",
    "Studienbeitrag", "ÖH-Beitrag", "Zahlschein", "Einspruch", "Beschwerde",
    "Rechtsmittel", "Rechtsmittelbelehrung", "aufschiebende Wirkung",
    "Zustellung", "RSa", "RSb", "Hinterlegung", "Abholfrist",
    "Hinterlegungsanzeige", "Parteiengehör", "Stellungnahme",
    "Ermittlungsverfahren", "Mängelbehebung", "Verbesserungsauftrag",
    "zurückgewiesen", "abgewiesen", "eingestellt", "stattgegeben",
    "rechtskräftig", "Säumniszuschlag", "Vorschreibung", "Gebühr",
    "Verwaltungsabgabe", "Verwaltungsstrafe", "Ersatzfreiheitsstrafe",
    "Exekution", "Mietzins", "Kaution", "Hauptmietvertrag", "Befristung",
    "Betriebskosten", "e-card", "Sozialversicherungsnummer",
    "beglaubigte Kopie", "Beglaubigung", "gerichtlich beeidete Übersetzung",
    "Apostille", "Vollmacht", "Zustellbevollmächtigter", "Vorsprache",
    "persönlich erscheinen", "Termin", "Lichtbild", "Reisepass", "Behörde",
    "Magistratsabteilung", "Bezirkshauptmannschaft", "Landespolizeidirektion",
]
_CATEGORIES = {
    "deadline", "consequence", "appeal", "delivery", "document", "money",
    "identity", "housing", "residence", "procedure", "authority",
}


def test_terms_cover_the_required_vocabulary():
    assert len(TERMS) >= 90
    have = [item["term"] for item in TERMS]
    assert len(have) == len(set(have))
    missing = [name for name in REQUIRED_TERMS if name not in set(have)]
    assert missing == []
    for item in TERMS:
        assert item["category"] in _CATEGORIES
        assert item["severity"] in {"high", "medium", "low"}
        assert len(item["plain"].split()) <= 12
        assert item["variants"]
        assert all(variant == variant.lower() for variant in item["variants"])


def test_request_documents_moves_past_christmas():
    text = (
        "Wir fordern Sie auf, die fehlenden Unterlagen binnen zwei Wochen nachzureichen, "
        "widrigenfalls der Antrag zurückgewiesen wird. GZ MA35-9/2814467-2026"
    )
    result = decode_letter(text, delivered_on="2026-12-10", today=TODAY)
    assert result["letter_type"] == "request_documents"
    assert result["reference_number"] == "MA35-9/2814467-2026"
    assert len(result["consequences"]) == 1
    assert result["deadlines"]
    deadline = result["deadlines"][0]
    assert deadline["kind"] == "relative_period"
    assert deadline["counted_from"] == "delivery"
    assert deadline["due_date"] == "2026-12-28"
    assert deadline["moved_because"]


def test_explicit_date_days_left_and_red_flag():
    result = decode_letter("Bitte senden Sie die Antwort bis 22.12.2026.", today=TODAY)
    assert result["deadlines"][0]["days_left"] == 4
    assert result["deadlines"][0]["due_date"] == "2026-12-22"
    assert any("22.12.2026" in flag or "2026-12-22" in flag for flag in result["red_flags"])


def test_fine_amount_and_appeal():
    text = "Strafverfügung. Es wird eine Geldstrafe von EUR 90,00 verhängt."
    result = decode_letter(text, today=TODAY)
    assert result["letter_type"] == "fine"
    assert result["appeal"]["right"] == "Einspruch"
    assert result["appeal"]["period"] == "2 weeks"
    assert result["appeal"]["from"] == "delivery"
    assert 90.0 in [item["amount"] for item in result["amounts"]]


def test_deadlines_move_off_sunday_and_good_friday():
    sunday = decode_letter("Bitte zahlen Sie bis 20.12.2026.", today=TODAY)
    assert sunday["deadlines"][0]["due_date"] == "2026-12-21"
    assert sunday["deadlines"][0]["moved_because"]

    friday = decode_letter("Einlangen bis 26.03.2027.", today=TODAY)
    assert friday["deadlines"][0]["due_date"] == "2027-03-30"
    assert friday["deadlines"][0]["moved_because"]


def test_personal_appearance():
    text = "Sie werden ersucht, persönlich bei der Behörde vorzusprechen."
    result = decode_letter(text, today=TODAY)
    assert result["must_appear_in_person"] is True
    assert result["must_appear_quote"]


def test_requested_documents_against_vault():
    text = "Reisepass, Studienerfolgsnachweis, Nachweis ausreichender Unterhaltsmittel"
    result = decode_letter(text, today=TODAY, vault_doc_types=["passport"])
    assert "study_success" in result["vault_check"]["missing"]
    assert "financial_proof" in result["vault_check"]["missing"]
    assert "passport" in result["vault_check"]["have"]


def test_parking_fine_without_delivery_date_is_not_passed():
    text = (
        "Wien, 27.11.2026\n"
        "Strafverfügung. Geldstrafe EUR 60,00. Ersatzfreiheitsstrafe 12 Stunden. "
        "Zahlungsfrist zwei Wochen ab Zustellung.\n"
        "Rechtsmittelbelehrung: Sie haben das Recht, gegen diese Strafverfügung "
        "binnen zwei Wochen nach Zustellung schriftlich Einspruch zu erheben."
    )
    result = decode_letter(text, today=TODAY)
    assert len(result["deadlines"]) == 1
    deadline = result["deadlines"][0]
    assert deadline["due_date"] is None
    assert deadline["days_left"] is None
    assert deadline["note"] == (
        "2 weeks from the day you received the letter "
        "– tell me that date and I'll calculate the exact deadline."
    )
    assert not any("passed" in flag.lower() for flag in result["red_flags"])
    assert "passed" not in result["plain_summary"].lower()


def test_empty_and_unrelated_text_are_low_confidence():
    for text in ("", "   ", "Banana bread needs flour, sugar and butter."):
        result = decode_letter(text, today=TODAY)
        assert result["confidence"] == "low"
        assert result["letter_type"] == "unknown"
        assert result["deadlines"] == []
        assert result["disclaimer"].startswith("Automatic reading")
