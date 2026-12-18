"""Ready-to-send submission PDF for an Austrian authority. No AI, no network."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "assets" / "fonts" / "DejaVuSans.ttf"
FONT_BOLD = ROOT / "assets" / "fonts" / "DejaVuSans-Bold.ttf"

FIXED_ORDER = [
    "passport",
    "residence_permit",
    "photo",
    "meldezettel",
    "rental_contract",
    "enrolment_confirmation",
    "study_success",
    "financial_proof",
    "health_insurance",
    "translation",
    "other",
]

NAME_DE = {
    "passport": "Reisepass (Kopie)",
    "residence_permit": "Aufenthaltstitel (Kopie)",
    "photo": "Lichtbild 35 × 45 mm",
    "meldezettel": "Meldebestätigung",
    "rental_contract": "Mietvertrag",
    "enrolment_confirmation": "Studienbestätigung / Inskriptionsbestätigung",
    "study_success": "Studienerfolgsnachweis",
    "financial_proof": "Nachweis ausreichender Unterhaltsmittel",
    "health_insurance": "Nachweis Krankenversicherung",
    "translation": "Beglaubigte Übersetzung",
}

NAME_EN = {
    "passport": "passport",
    "residence_permit": "residence permit",
    "photo": "photo",
    "meldezettel": "registration confirmation",
    "rental_contract": "rental contract",
    "enrolment_confirmation": "enrolment confirmation",
    "study_success": "study success",
    "financial_proof": "financial proof",
    "health_insurance": "health insurance",
    "translation": "certified translation",
    "other": "other document",
}

_UMLAUT = str.maketrans({
    "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
    "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
})

PROBLEM_STATUS = {"fail", "missing", "warn"}
A4_W = 210.0
A4_H = 297.0

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "build_submission_pack",
        "description": "Build a ready-to-send PDF submission pack from the document vault.",
        "parameters": {
            "type": "object",
            "properties": {
                "purpose": {
                    "type": "string",
                    "description": "Subject line, for example Nachreichung von Unterlagen.",
                },
                "reference_number": {
                    "type": "string",
                    "description": "Authority file number (GZ). Omit when it is not known.",
                },
                "authority": {
                    "type": "string",
                    "description": "Receiving authority. Defaults to MA 35.",
                },
                "requested_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Document types to attach, in this order.",
                },
                "letter_date": {
                    "type": "string",
                    "description": "Date of the authority letter, YYYY-MM-DD or TT.MM.JJJJ.",
                },
            },
            "required": ["purpose"],
        },
    },
}


def build_submission_pack(
    profile: dict,
    documents: list[dict],
    purpose: str,
    reference_number: str | None = None,
    authority: str = "MA 35",
    requested_types: list[str] | None = None,
    letter_date: str | None = None,
    preflight_result: dict | None = None,
    out_dir: str = "output",
    today: str | None = None,
) -> dict:
    profile = profile or {}
    purpose = purpose or ""
    authority = authority or "MA 35"
    ref = (reference_number or "").strip() or None
    today_iso = _today_iso(today)
    today_de = _format_de(today_iso)

    chosen, not_attached, warnings = _select_documents(documents, requested_types)
    problems = _preflight_problems(preflight_result)
    internal = bool(preflight_result) and preflight_result.get("status") in ("red", "yellow")
    if internal and problems:
        warnings.extend(problems)

    attached = []
    cursor = 3
    for nr, doc in enumerate(chosen, start=1):
        start = cursor
        end = cursor + doc["n_pages"]
        attached.append({
            "nr": nr,
            "doc_type": doc["doc_type"],
            "name_de": _name_de(doc["doc_type"], doc.get("title")),
            "pages": _page_range(start, end),
            "valid": _format_de(doc.get("valid_until") or ""),
            "file": doc["file"],
            "kind": doc["kind"],
        })
        cursor = end + 1

    writer = PdfWriter()
    _add_fpdf(writer, _cover_pdf(
        profile, purpose, ref, authority, letter_date, today_de, bool(not_attached),
    ))
    _add_fpdf(writer, _index_pdf(attached, [_name_de(t) for t in not_attached]))
    for item in attached:
        _add_fpdf(writer, _separator_pdf(item["nr"], item["name_de"]))
        if item["kind"] == "image":
            _add_fpdf(writer, _image_pdf(item["file"]))
        else:
            _add_pdf_file(writer, item["file"])
    if internal:
        _add_fpdf(writer, _internal_pdf(preflight_result.get("status"), problems))

    total = len(writer.pages)
    _stamp_footers(writer, profile, ref, total)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    slug = _slugify(ref) if ref else _slugify(purpose)
    filename = f"Beilagen_{_slugify(profile.get('last_name') or '')}_{slug}_{today_iso}.pdf"
    pdf_path = out / filename
    with pdf_path.open("wb") as handle:
        writer.write(handle)

    page_count = total
    summary = _summary(
        page_count,
        len(attached),
        [_name_en(t) for t in not_attached],
        bool(internal and problems),
    )
    return {
        "pdf_path": str(pdf_path),
        "page_count": page_count,
        "file_size_kb": pdf_path.stat().st_size // 1024,
        "attached": [
            {"nr": a["nr"], "doc_type": a["doc_type"], "name_de": a["name_de"], "pages": a["pages"]}
            for a in attached
        ],
        "not_attached": not_attached,
        "warnings": warnings,
        "summary_text": summary,
    }


def run_tool(args, profile, documents, preflight_result=None):
    args = args or {}
    return build_submission_pack(
        profile,
        documents,
        purpose=args.get("purpose") or "",
        reference_number=args.get("reference_number"),
        authority=args.get("authority") or "MA 35",
        requested_types=args.get("requested_types"),
        letter_date=args.get("letter_date"),
        preflight_result=preflight_result,
    )


def load_demo_person(folder):
    folder = Path(folder)
    profile = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
    documents = []
    for sub in ("already_in_vault", "send_during_demo"):
        base = folder / sub
        if not base.is_dir():
            continue
        files = [p for p in base.rglob("*") if p.is_file() and not p.name.startswith(".")]
        for path in sorted(files, key=lambda p: str(p).lower()):
            stem = path.stem
            doc_type = "photo" if stem == "passport_photo" else stem
            documents.append({
                "doc_type": doc_type,
                "file": str(path),
                "title": stem,
            })
    return profile, documents


def _select_documents(documents, requested_types):
    groups: dict[str, list] = {}
    seen: list[str] = []
    for doc in documents or []:
        if not isinstance(doc, dict):
            continue
        doc_type = (doc.get("doc_type") or "other").strip() or "other"
        groups.setdefault(doc_type, []).append(doc)
        if doc_type not in seen:
            seen.append(doc_type)

    if requested_types is not None:
        order = []
        for doc_type in requested_types:
            if doc_type not in order:
                order.append(doc_type)
    else:
        order = [doc_type for doc_type in FIXED_ORDER if doc_type in groups]
        for doc_type in seen:
            if doc_type not in order:
                order.append(doc_type)

    chosen = []
    not_attached = []
    warnings = []
    for doc_type in order:
        good = []
        for doc in groups.get(doc_type) or []:
            kind = _classify(doc.get("file"))
            if kind is None:
                name = Path(str(doc.get("file") or "")).name or doc_type
                warnings.append(f"Could not read {name} ({doc_type}) and left it out.")
                continue
            good.append((doc, kind))
        if not good:
            not_attached.append(doc_type)
            continue
        for doc, (kind, n_pages) in good:
            chosen.append({
                "doc_type": doc_type,
                "file": doc.get("file"),
                "title": doc.get("title"),
                "valid_until": doc.get("valid_until"),
                "kind": kind,
                "n_pages": n_pages,
            })
    return chosen, not_attached, warnings


def _classify(file_path):
    if not file_path:
        return None
    path = Path(file_path)
    if not path.is_file():
        return None
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _classify_pdf(path)
    if suffix in {".jpg", ".jpeg", ".png"}:
        return _classify_image(path)
    pdf = _classify_pdf(path)
    if pdf:
        return pdf
    return _classify_image(path)


def _classify_pdf(path: Path):
    try:
        reader = PdfReader(str(path))
        count = len(reader.pages)
        if count < 1:
            return None
        _ = reader.pages[0].mediabox
        return ("pdf", count)
    except Exception:
        return None


def _classify_image(path: Path):
    try:
        with Image.open(path) as image:
            ImageOps.exif_transpose(image).convert("RGB")
        return ("image", 1)
    except Exception:
        return None


def _preflight_problems(preflight_result):
    if not preflight_result:
        return []
    problems = []
    for check in preflight_result.get("checks") or []:
        if not isinstance(check, dict):
            continue
        if check.get("status") not in PROBLEM_STATUS:
            continue
        title = (check.get("title") or "").strip()
        detail = (check.get("detail") or "").strip()
        if title and detail:
            problems.append(f"{title} – {detail}")
        else:
            problems.append(title or detail)
        if len(problems) == 5:
            break
    return [p for p in problems if p]


def _name_de(doc_type: str, title: str | None = None) -> str:
    if doc_type == "other":
        return (title or "").strip() or "Sonstige Unterlage"
    if doc_type in NAME_DE:
        return NAME_DE[doc_type]
    return (title or "").strip() or "Sonstige Unterlage"


def _name_en(doc_type: str) -> str:
    return NAME_EN.get(doc_type, doc_type.replace("_", " "))


def _page_range(start: int, end: int) -> str:
    if start == end:
        return str(start)
    return f"{start}–{end}"


def _summary(page_count: int, attached_count: int, missing_en: list[str], preflight_note: bool) -> str:
    text = f"Your submission pack is ready: {page_count} pages, {attached_count} documents attached."
    if missing_en:
        text += " Still missing: " + ", ".join(missing_en) + "."
    text += " Attach it to the email draft or print it for your appointment."
    if preflight_note:
        text += " Check the internal note on the last page first."
    if len(text) > 600:
        text = text[:600].rstrip()
    return text


def _today_iso(today: str | None) -> str:
    if not today:
        return datetime.now(ZoneInfo("Europe/Vienna")).date().isoformat()
    value = today.strip()
    german = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", value)
    if german:
        day, month, year = german.groups()
        return f"{year}-{month}-{day}"
    return value


def _format_de(value: str) -> str:
    value = (value or "").strip()
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    if iso:
        year, month, day = iso.groups()
        return f"{day}.{month}.{year}"
    german = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", value)
    if german:
        day, month, year = german.groups()
        return f"{int(day):02d}.{int(month):02d}.{year}"
    return value


def _slugify(text: str) -> str:
    text = (text or "").translate(_UMLAUT).replace("/", "-")
    chars = []
    for char in text:
        if ("A" <= char <= "Z") or ("a" <= char <= "z") or char.isdigit() or char in "_-":
            chars.append(char)
        elif char.isspace():
            chars.append("-")
    slug = re.sub(r"-{2,}", "-", "".join(chars)).strip("-")
    return slug


def _new_pdf() -> FPDF:
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(18, 16, 18)
    pdf.add_font("DejaVu", "", str(FONT))
    pdf.add_font("DejaVu", "B", str(FONT_BOLD))
    pdf.add_page()
    pdf.set_font("DejaVu", size=11)
    return pdf


def _line(pdf: FPDF, text: str, h: float = 6, size: float = 11, bold: bool = False, align: str = "L"):
    pdf.set_font("DejaVu", "B" if bold else "", size)
    pdf.cell(0, h, text, align=align, new_x="LMARGIN", new_y="NEXT")


def _person_name(profile: dict) -> tuple[str, str, str]:
    first = str(profile.get("first_name") or "").strip()
    last = str(profile.get("last_name") or "").strip()
    full = f"{first} {last}".strip()
    return first, last, full


def _cover_pdf(profile, purpose, ref, authority, letter_date, today_de, missing: bool) -> FPDF:
    _, _, full = _person_name(profile)
    pdf = _new_pdf()
    if full:
        _line(pdf, full, h=7, size=12, bold=True)
    street = str(profile.get("address_street") or "").strip()
    if street:
        _line(pdf, street)
    zip_code = str(profile.get("address_zip") or "").strip()
    if zip_code:
        _line(pdf, f"{zip_code} Wien")
    email = str(profile.get("email") or "").strip()
    if email:
        _line(pdf, email)
    phone = str(profile.get("phone") or "").strip()
    if phone:
        _line(pdf, phone)

    pdf.ln(6)
    _line(pdf, "An")
    if authority == "MA 35":
        _line(pdf, "Magistrat der Stadt Wien")
        _line(pdf, "Magistratsabteilung 35 – Einwanderung und Staatsbürgerschaft")
    elif authority:
        _line(pdf, str(authority))

    pdf.ln(6)
    _line(pdf, f"Wien, {today_de}", align="R")
    pdf.ln(3)
    if ref:
        _line(pdf, f"GZ: {ref}")
    dob = _format_de(str(profile.get("date_of_birth") or ""))
    if full and dob:
        _line(pdf, f"Betreff: {purpose} – {full}, geb. {dob}")
    elif full:
        _line(pdf, f"Betreff: {purpose} – {full}")
    else:
        _line(pdf, f"Betreff: {purpose}")

    pdf.ln(4)
    _line(pdf, "Sehr geehrte Damen und Herren,")
    pdf.ln(2)
    if letter_date and str(letter_date).strip():
        when = _format_de(str(letter_date))
        _line(pdf, f"bezugnehmend auf Ihr Schreiben vom {when} übermittle ich Ihnen")
        _line(pdf, "anbei die angeforderten Unterlagen.")
    else:
        _line(pdf, "anbei übermittle ich Ihnen die folgenden Unterlagen.")
    pdf.ln(2)
    _line(pdf, "Eine Aufstellung der Beilagen finden Sie auf der folgenden Seite.")
    if missing:
        _line(pdf, "Die noch fehlenden Unterlagen werde ich umgehend nachreichen.")
    pdf.ln(2)
    _line(pdf, "Für Rückfragen stehe ich Ihnen gerne zur Verfügung.")
    pdf.ln(6)
    _line(pdf, "Mit freundlichen Grüßen")
    pdf.ln(8)
    if full:
        _line(pdf, full)
    nationality = str(profile.get("nationality") or "").strip()
    if nationality:
        _line(pdf, f"Staatsangehörigkeit: {nationality}")
    return pdf


def _index_pdf(attached: list[dict], missing_names: list[str]) -> FPDF:
    pdf = _new_pdf()
    _line(pdf, "Beilagenverzeichnis", h=8, size=16, bold=True)
    pdf.ln(3)
    widths = (14, 100, 28, 32)
    pdf.set_font("DejaVu", "B", 10)
    for width, text in zip(widths, ("Nr.", "Unterlage", "Seiten", "Gültig bis")):
        pdf.cell(width, 7, text, new_x="RIGHT", new_y="TOP")
    pdf.ln(8)
    pdf.set_font("DejaVu", "", 9)
    for item in attached:
        values = (str(item["nr"]), item["name_de"], item["pages"], item["valid"])
        for width, text in zip(widths, values):
            pdf.cell(width, 6, text, new_x="RIGHT", new_y="TOP")
        pdf.ln(6)
    if missing_names:
        pdf.ln(4)
        _line(pdf, "Noch nicht beigelegt – wird nachgereicht:")
        for name in missing_names:
            _line(pdf, name)
    return pdf


def _separator_pdf(nr: int, name_de: str) -> FPDF:
    pdf = _new_pdf()
    pdf.ln(50)
    _line(pdf, f"Beilage {nr}: {name_de}", h=10, size=16, bold=True)
    return pdf


def _image_pdf(file_path) -> FPDF:
    with Image.open(file_path) as image:
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        width_px, height_px = rgb.size
        buffer = BytesIO()
        rgb.save(buffer, format="JPEG", quality=80)
    buffer.seek(0)
    max_w = A4_W - 30
    max_h = A4_H - 30
    width = max_w
    height = width * height_px / width_px
    if height > max_h:
        height = max_h
        width = height * width_px / height_px
    pdf = _new_pdf()
    pdf.image(buffer, x=15, y=15, w=width, h=height)
    return pdf


def _internal_pdf(status, problems: list[str]) -> FPDF:
    pdf = _new_pdf()
    _line(pdf, "Interner Hinweis – nicht einreichen", h=9, size=16, bold=True)
    pdf.ln(4)
    _line(pdf, f"Status: {status}", h=7, size=12)
    pdf.ln(2)
    for problem in problems[:5]:
        _line(pdf, problem, h=6, size=11)
    return pdf


def _add_fpdf(writer: PdfWriter, pdf: FPDF):
    reader = PdfReader(BytesIO(bytes(pdf.output())))
    for page in reader.pages:
        writer.add_page(page)


def _add_pdf_file(writer: PdfWriter, file_path):
    reader = PdfReader(str(file_path))
    for page in reader.pages:
        writer.add_page(page)


def _footer_text(profile: dict, ref: str | None, page_no: int, total: int) -> str:
    _, _, _full = _person_name(profile)
    last = str(profile.get("last_name") or "").strip()
    first = str(profile.get("first_name") or "").strip()
    who = f"{last} {first}".strip()
    if ref and who:
        return f"{who} · GZ {ref} · Seite {page_no}/{total}"
    if ref:
        return f"GZ {ref} · Seite {page_no}/{total}"
    if who:
        return f"{who} · Seite {page_no}/{total}"
    return f"Seite {page_no}/{total}"


def _footer_page(text: str):
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(0, 0, 0)
    pdf.add_font("DejaVu", "", str(FONT))
    pdf.add_page()
    pdf.set_font("DejaVu", size=8)
    pdf.set_xy(0, A4_H - 8 - 3)
    pdf.cell(A4_W, 3, text, align="C")
    reader = PdfReader(BytesIO(bytes(pdf.output())))
    return reader.pages[0]


def _stamp_footers(writer: PdfWriter, profile: dict, ref: str | None, total: int):
    for index in range(1, total):
        text = _footer_text(profile, ref, index + 1, total)
        writer.pages[index].merge_page(_footer_page(text))


def _render_preview(pdf_path: str, preview_dir: str = "output"):
    import pypdfium2 as pdfium

    out = Path(preview_dir)
    out.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(pdf_path)
    targets = ((0, out / "preview_cover.png"), (1, out / "preview_index.png"))
    try:
        for index, dest in targets:
            page = document[index]
            bitmap = page.render(scale=2)
            bitmap.to_pil().save(dest)
            bitmap.close()
            page.close()
    finally:
        document.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build a ready-to-send submission pack PDF")
    parser.add_argument("folder")
    parser.add_argument("--ref", default=None)
    parser.add_argument("--purpose", required=True)
    parser.add_argument("--letter-date", default=None)
    parser.add_argument("--requested", default=None)
    parser.add_argument("--authority", default="MA 35")
    parser.add_argument("--out-dir", default="output")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args(argv)

    profile, documents = load_demo_person(args.folder)
    requested = None
    if args.requested is not None:
        requested = [part.strip() for part in args.requested.split(",") if part.strip()]
    result = build_submission_pack(
        profile,
        documents,
        purpose=args.purpose,
        reference_number=args.ref,
        authority=args.authority,
        requested_types=requested,
        letter_date=args.letter_date,
        out_dir=args.out_dir,
    )
    print(result["summary_text"])
    print(result["pdf_path"])
    if args.preview:
        _render_preview(result["pdf_path"])
    return result


if __name__ == "__main__":
    main()
