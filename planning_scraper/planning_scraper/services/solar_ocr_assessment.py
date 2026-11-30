"""Prioritise image-only PDF pages for a potential offline OCR pass."""

import argparse
import csv
import importlib.util
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from pypdf import PdfReader

from planning_scraper.services.solar_pdf_analyzer import (
    SOLAR_PV_PATTERN,
    _contains_raster_image,
)

ASSESSMENT_FIELDS = [
    "document_name",
    "page_number",
    "text_extracted",
    "images_detected",
    "likely_document_page_type",
    "ocr_priority",
    "reason_for_prioritisation",
]

SECTION_PATTERN = re.compile(r"\bappendix\s+([a-z])\s*:\s*([^\n]+)", re.IGNORECASE)
DIRECT_DRAWING_CUES = re.compile(
    r"\b(?:roof\s+(?:plan|layout)|pv\s+layout|renewable\s+energy\s+schedule)\b",
    re.IGNORECASE,
)
TECHNICAL_DRAWING_CUE = re.compile(
    r"\b(?:technical\s+drawing|drawing\s+no\.?|scale\s*[:=])\b",
    re.IGNORECASE,
)
ENERGY_MODEL_PATTERN = re.compile(r"\benergy\s+model\s+data\b", re.IGNORECASE)
SECTION_RESET_PATTERN = re.compile(r"\b1\s+background\b", re.IGNORECASE)


def detect_ocr_capabilities() -> Dict[str, bool]:
    """Report common local OCR tools without installing or invoking them."""
    python_tools = ("pytesseract", "easyocr", "paddleocr", "ocrmypdf")
    capabilities = {name: importlib.util.find_spec(name) is not None for name in python_tools}
    for executable in ("tesseract", "ocrmypdf"):
        capabilities[executable] = shutil.which(executable) is not None
    return capabilities


def _section_label(text: str) -> Optional[Tuple[str, str]]:
    match = SECTION_PATTERN.search(text)
    if not match:
        return None
    appendix, title = match.groups()
    title = " ".join(title.split()).strip(" .")
    if ENERGY_MODEL_PATTERN.search(title):
        phase = re.search(r"\b(baseline|be\s+lean|be\s+clean|be\s+green)\b", title, re.I)
        phase_name = " ".join(phase.group(1).split()).title() if phase else "unspecified phase"
        return "energy_model", f"Energy model calculations ({phase_name})"
    if "manufacturers datasheet" in title.lower():
        return "manufacturer", "Manufacturer datasheet appendix"
    if "circular economy" in title.lower():
        return "circular", "Circular economy appendix"
    if re.search(r"\bwlca\b|whole\s+life\s+carbon", title, re.I):
        return "wlca", "Whole-life carbon appendix"
    return "appendix", f"Appendix {appendix.upper()}: {title}"


def _nearby_context(texts: Sequence[str], page_index: int, radius: int = 2) -> str:
    start = max(0, page_index - radius)
    end = min(len(texts), page_index + radius + 1)
    return " ".join(texts[start:end])


def _page_type_and_priority(
    document_name: str,
    page_index: int,
    texts: Sequence[str],
    page_aspect_ratio: float,
) -> Tuple[str, str, str]:
    context = _nearby_context(texts, page_index)
    direct_solar = SOLAR_PV_PATTERN.search(context) is not None
    drawing_cue = DIRECT_DRAWING_CUES.search(context) is not None
    technical_drawing = TECHNICAL_DRAWING_CUE.search(context) is not None

    sections = [
        (index, label)
        for index, text in enumerate(texts)
        if (label := _section_label(text)) is not None
    ]
    previous_sections = [(index, label) for index, label in sections if index <= page_index]
    section = (
        (page_index - previous_sections[-1][0], *previous_sections[-1])
        if previous_sections
        else min(
            (
                (index - page_index, index, label)
                for index, label in sections
                if 0 < index - page_index <= 10
            ),
            default=None,
        )
    )
    section_info = section[2] if section else None
    latest_reset = max(
        (
            index
            for index, text in enumerate(texts)
            if index <= page_index and SECTION_RESET_PATTERN.search(text)
        ),
        default=-1,
    )
    if section and latest_reset > section[1]:
        section_info = None
    has_previous_energy_section = any(
        index <= page_index and label[0] == "energy_model" for index, label in sections
    )
    if (
        section_info
        and section[1] > page_index
        and section_info[0] == "energy_model"
        and "be lean" in section_info[1].lower()
        and not has_previous_energy_section
    ):
        section_info = (
            "energy_model",
            "Energy model calculations (likely Appendix A baseline)",
        )
    context_lower = context.lower()

    if drawing_cue:
        page_type = "Roof plan / PV layout / renewable energy schedule"
    elif section_info:
        page_type = section_info[1]
    elif "circular economy" in context_lower:
        page_type = "Circular economy content"
    elif "wlca" in context_lower or "whole life carbon" in context_lower:
        page_type = "Whole-life carbon content"
    elif re.search(r"energy[\s_-]+statement", document_name, re.IGNORECASE):
        page_type = "Energy statement page (section unclear)"
    elif re.search(r"sustainability[\s_-]+statement", document_name, re.IGNORECASE):
        page_type = "Sustainability statement page (section unclear)"
    elif page_aspect_ratio > 1.15:
        page_type = "Landscape image page; possible technical drawing"
    else:
        page_type = "Page type unclear"

    if direct_solar:
        return (
            page_type,
            "high",
            "Nearby extracted text explicitly mentions solar PV/photovoltaics; inspect this page first.",
        )
    if drawing_cue:
        return (
            page_type,
            "high",
            "Nearby extracted text identifies a roof plan, PV layout, or renewable-energy schedule.",
        )
    if (
        (section_info and section_info[0] in {"circular", "wlca", "manufacturer"})
        or "circular economy" in context_lower
        or re.search(r"\bwlca\b|whole\s+life\s+carbon", context_lower)
    ):
        return (
            page_type,
            "low",
            "Context identifies non-PV circular-economy, whole-life-carbon, or manufacturer material.",
        )
    if section_info and section_info[0] == "energy_model":
        phase = page_type.rsplit("(", 1)[-1].rstrip(")").lower()
        if "green" in phase:
            return (
                page_type,
                "medium",
                "Be green energy-model calculations may contain renewable-generation results; review selectively.",
            )
        return (
            page_type,
            "low",
            "Energy-model appendix identified, but its baseline/efficiency phase has no nearby PV-specific cue.",
        )
    if technical_drawing or (page_aspect_ratio > 1.15 and not section_info):
        return (
            page_type,
            "medium",
            "Drawing-like context or landscape page; inspect only after PV-specific pages.",
        )
    return (
        page_type,
        "low",
        "No nearby PV-specific or renewable-layout cue; likely general appendix/supporting material.",
    )


def assess_pdf(pdf_path: Path) -> List[dict]:
    """Assess each page from local text, image resources, headings, and page geometry."""
    reader = PdfReader(str(pdf_path))
    texts = []
    image_flags = []
    aspect_ratios = []
    for page in reader.pages:
        texts.append(page.extract_text() or "")
        try:
            image_flags.append(_contains_raster_image(page.get("/Resources")))
        except Exception:
            image_flags.append(None)
        box = page.mediabox
        width, height = float(box.width), float(box.height)
        aspect_ratios.append(width / height if height else 0)

    records = []
    for page_index, text in enumerate(texts):
        if text.strip():
            priority = "not_required"
            reason = "Embedded text was extracted; OCR is not required for this page."
            page_type = "Text-readable page"
        elif image_flags[page_index] is not True:
            priority = "low"
            reason = (
                "No embedded text and no raster image was confirmed; OCR may not help."
                if image_flags[page_index] is False
                else "No embedded text; image detection was inconclusive."
            )
            page_type = "Page type unclear"
        else:
            page_type, priority, reason = _page_type_and_priority(
                pdf_path.name, page_index, texts, aspect_ratios[page_index]
            )
        records.append(
            {
                "document_name": pdf_path.name,
                "page_number": page_index + 1,
                "text_extracted": bool(text.strip()),
                "images_detected": image_flags[page_index],
                "likely_document_page_type": page_type,
                "ocr_priority": priority,
                "reason_for_prioritisation": reason,
            }
        )
    return records


def assess_folder(input_dir: Path, output_csv: Path) -> dict:
    """Write a page-level OCR prioritisation report for local PDFs."""
    pdf_paths = sorted(
        path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() == ".pdf"
    )
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    totals = {
        "documents_assessed": len(pdf_paths),
        "pages_assessed": 0,
        "ocr_candidates": 0,
        "high_priority": 0,
        "medium_priority": 0,
        "low_priority": 0,
        "output_csv": str(output_csv),
    }
    with output_csv.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=ASSESSMENT_FIELDS)
        writer.writeheader()
        for pdf_path in pdf_paths:
            for record in assess_pdf(pdf_path):
                writer.writerow(record)
                totals["pages_assessed"] += 1
                if not record["text_extracted"] and record["images_detected"] is True:
                    totals["ocr_candidates"] += 1
                    totals[f"{record['ocr_priority']}_priority"] += 1
    return totals


def main(argv: Optional[Sequence[str]] = None) -> None:
    project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=project_root / "input" / "solar_pdfs",
        help="Folder containing authorised local PDFs (searched recursively)",
    )
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=project_root / "output" / "solar_ocr_assessment.csv",
        help="CSV path for page-level OCR priorities",
    )
    args = parser.parse_args(argv)
    if not args.input_dir.is_dir():
        parser.error(f"Input folder does not exist: {args.input_dir}")
    result = assess_folder(args.input_dir, args.output_csv)
    capabilities = detect_ocr_capabilities()
    available = [name for name, present in capabilities.items() if present]
    print(f"Documents assessed: {result['documents_assessed']}")
    print(f"Pages assessed: {result['pages_assessed']}")
    print(f"Pages with images and no text: {result['ocr_candidates']}")
    print(
        f"High / medium / low OCR priority: {result['high_priority']} / "
        f"{result['medium_priority']} / {result['low_priority']}"
    )
    print(f"Local OCR capability: {', '.join(available) if available else 'not detected'}")
    print(f"CSV: {result['output_csv']}")


if __name__ == "__main__":
    main()
