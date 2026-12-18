"""Tests for agent/submission_pack.py (spec: docs/submission_pack_spec.md). No network."""

from pathlib import Path

import pytest
from fpdf import FPDF
from PIL import Image
from pypdf import PdfReader

from agent import submission_pack as sp

TODAY = "2026-12-18"
REF = "MA35-9/2814467-2026"

PROFILE = {
    "first_name": "Olena",
    "last_name": "Kovalenko",
    "date_of_birth": "14.03.2004",
    "nationality": "Ukraine",
    "address_street": "Seestadtstraße 27/3/12",
    "address_zip": "1220",
    "email": "olena.kovalenko.demo@example.com",
}


def _pdf(path, pages, label):
    pdf = FPDF()
    pdf.set_font("Helvetica", size=14)
    for i in range(pages):
        pdf.add_page()
        pdf.cell(0, 10, f"{label} page {i + 1}")
    pdf.output(str(path))
    return str(path)


def _jpg(path):
    Image.new("RGB", (800, 1100), (240, 240, 240)).save(path, "JPEG")
    return str(path)


@pytest.fixture
def docs(tmp_path):
    return [
        {"doc_type": "study_success", "file": _pdf(tmp_path / "study.pdf", 2, "Studienerfolg")},
        {"doc_type": "enrolment_confirmation", "file": _pdf(tmp_path / "enrol.pdf", 1, "Inskription"),
         "valid_until": "2027-03-31"},
        {"doc_type": "photo", "file": _jpg(tmp_path / "photo.jpg")},
    ]


def _text(pdf_path):
    return [page.extract_text() or "" for page in PdfReader(pdf_path).pages]


def _build(docs, tmp_path, **kw):
    kw.setdefault("reference_number", REF)
    kw.setdefault("today", TODAY)
    return sp.build_submission_pack(PROFILE, docs, "Nachreichung von Unterlagen", out_dir=str(tmp_path / "out"), **kw)


def test_pack_structure_and_page_count(docs, tmp_path):
    result = _build(docs, tmp_path)
    pages = _text(result["pdf_path"])
    # cover + index + (separator + 2) + (separator + 1) + (separator + 1 image page)
    assert result["page_count"] == len(pages) == 2 + 3 + 2 + 2
    assert "Sehr geehrte Damen und Herren" in pages[0]
    assert "Beilagenverzeichnis" in pages[1]
    assert Path(result["pdf_path"]).stat().st_size // 1024 == result["file_size_kb"]


def test_footer_on_every_page_except_cover(docs, tmp_path):
    result = _build(docs, tmp_path)
    pages = _text(result["pdf_path"])
    total = len(pages)
    assert "Seite 1/" not in pages[0]
    for i, text in enumerate(pages[1:], start=2):
        assert f"Seite {i}/{total}" in text, f"footer missing on page {i}"
        assert "Kovalenko Olena" in text and REF in text


def test_order_follows_requested_types_and_index_ranges(docs, tmp_path):
    requested = ["enrolment_confirmation", "study_success", "photo"]
    result = _build(docs, tmp_path, requested_types=requested)
    assert [a["doc_type"] for a in result["attached"]] == requested
    assert [a["nr"] for a in result["attached"]] == [1, 2, 3]
    # enrolment: separator p3, doc p4 / study: separator p5, doc p6-7 / photo: separator p8, image p9
    assert [a["pages"].replace("–", "-") for a in result["attached"]] == ["3-4", "5-7", "8-9"]
    pages = _text(result["pdf_path"])
    assert "Beilage 1" in pages[2] and "Studienbestätigung" in pages[2]


def test_image_becomes_a4_page(docs, tmp_path):
    result = _build(docs, tmp_path, requested_types=["photo"])
    reader = PdfReader(result["pdf_path"])
    last = reader.pages[-1]
    width, height = float(last.mediabox.width), float(last.mediabox.height)
    assert abs(width - 595) < 3 and abs(height - 842) < 3


def test_missing_requested_document_is_listed_not_attached(docs, tmp_path):
    result = _build(docs, tmp_path, requested_types=["study_success", "financial_proof"])
    assert result["not_attached"] == ["financial_proof"]
    assert "financial_proof" not in [a["doc_type"] for a in result["attached"]]
    pages = _text(result["pdf_path"])
    assert "wird nachgereicht" in pages[1]
    assert "Nachweis ausreichender Unterhaltsmittel" in pages[1]
    assert "nachreichen" in pages[0]
    assert "financial" in result["summary_text"].lower() or "funds" in result["summary_text"].lower()


def test_no_reference_number_means_no_gz_anywhere(docs, tmp_path):
    result = _build(docs, tmp_path, reference_number=None)
    for text in _text(result["pdf_path"]):
        assert "GZ" not in text
    assert "/" not in Path(result["pdf_path"]).name


def test_letter_date_on_cover(docs, tmp_path):
    with_date = _build(docs, tmp_path, letter_date="2026-12-04")
    assert "Schreiben vom 04.12.2026" in _text(with_date["pdf_path"])[0]
    without = _build(docs, tmp_path)
    assert "Schreiben vom" not in _text(without["pdf_path"])[0]


def test_umlauts_render(docs, tmp_path):
    result = _build(docs, tmp_path)
    cover = _text(result["pdf_path"])[0]
    assert "Seestadtstraße" in cover
    assert "Staatsbürgerschaft" in cover


def test_red_preflight_adds_internal_note_last_and_keeps_cover_clean(docs, tmp_path):
    preflight = {"status": "red", "checks": [
        {"title": "Funds meet the 2026 minimum", "status": "fail", "detail": "1,820.96 € short"},
        {"title": "Passport", "status": "ok", "detail": "valid"},
    ]}
    result = _build(docs, tmp_path, preflight_result=preflight)
    pages = _text(result["pdf_path"])
    assert "Interner Hinweis" in pages[-1]
    assert "1,820.96" in pages[-1]
    assert "Interner Hinweis" not in pages[0] and "1,820.96" not in pages[0]
    assert result["warnings"]
    assert result["page_count"] == len(pages)


def test_green_preflight_has_no_internal_note(docs, tmp_path):
    result = _build(docs, tmp_path, preflight_result={"status": "green", "checks": []})
    assert "Interner Hinweis" not in _text(result["pdf_path"])[-1]


def test_unreadable_file_is_skipped_with_warning(docs, tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_text("not a pdf")
    result = _build(docs + [{"doc_type": "passport", "file": str(broken)}], tmp_path)
    assert "passport" in result["not_attached"]
    assert result["warnings"]


def test_safe_file_name(docs, tmp_path):
    name = Path(_build(docs, tmp_path)["pdf_path"]).name
    assert name == "Beilagen_Kovalenko_MA35-9-2814467-2026_2026-12-18.pdf"


def test_summary_text(docs, tmp_path):
    summary = _build(docs, tmp_path)["summary_text"]
    assert len(summary) <= 600
    assert "pages" in summary and "attached" in summary


def test_tool_schema_and_run_tool(docs):
    assert sp.TOOL_SCHEMA["function"]["name"] == "build_submission_pack"
    result = sp.run_tool({"purpose": "Nachreichung von Unterlagen", "reference_number": REF}, PROFILE, docs)
    assert Path(result["pdf_path"]).exists()


def test_load_demo_person():
    folder = Path(__file__).resolve().parent.parent / "demo_people" / "1_Olena_nonEU_student"
    profile, documents = sp.load_demo_person(str(folder))
    types = {d["doc_type"] for d in documents}
    assert profile["last_name"] == "Kovalenko"
    assert {"passport", "study_success", "financial_proof", "photo"} <= types
