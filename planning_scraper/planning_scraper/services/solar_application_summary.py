"""Consolidate solar PDF findings into one local record per application."""

import argparse
import csv
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from planning_scraper.services.solar_pdf_analyzer import (
    CAPACITY_PATTERN,
    SOLAR_PV_PATTERN,
    extract_pdf_pages,
)

SUMMARY_FIELDS = [
    "application_reference",
    "site_document_identifier",
    "solar_pv_classification",
    "pv_area",
    "pv_capacity",
    "panel_count",
    "annual_generation_kwh",
    "evidence_document",
    "evidence_page",
    "supporting_text",
    "ocr_review_required",
]

FILENAME_REFERENCE_PATTERN = re.compile(
    r"(?P<year>\d{2})[_-](?P<number>\d{4,5})[_-](?P<type>FULL|FULMAJ|LBC|NMA)\b",
    re.IGNORECASE,
)
APPLICATION_NUMBER_PATTERN = re.compile(
    r"\bapplication\s+number\s*:\s*(\d{2}/\d{4,5}/[A-Z]{2,})\b",
    re.IGNORECASE,
)
AREA_PATTERN = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>m\s*(?:²|2)|sqm|square\s+met(?:er|re)s?)(?!\w)",
    re.IGNORECASE,
)
PANEL_COUNT_PATTERN = re.compile(
    r"\b(?P<count>\d{1,5})\s+(?:(?:solar|photovoltaic|pv)\s+){0,2}panels?\b",
    re.IGNORECASE,
)
ANNUAL_GENERATION_PATTERN = re.compile(
    r"\b(?P<value>\d[\d,]*(?:\.\d+)?)\s*kwh\b"
    r"(?=[^.!?]{0,80}\b(?:per\s+year|a\s+year|annual(?:ly)?|/year|pa)\b)",
    re.IGNORECASE,
)
EXPLICIT_EXISTING_PATTERN = re.compile(
    r"\b(?:existing|already\s+installed|currently\s+installed)\b"
    r"[^.!?]{0,80}\b(?:solar\s+pv|photovoltaic|pv\s+panels?)\b"
    r"|\b(?:solar\s+pv|photovoltaic|pv\s+panels?)\b"
    r"[^.!?]{0,80}\b(?:already\s+installed|currently\s+installed)\b",
    re.IGNORECASE,
)
PROPOSED_PATTERN = re.compile(
    r"\b(?:proposed|will\s+be\s+(?:installed|integrated|provided)|"
    r"installation\s+of|to\s+install|is\s+to\s+be\s+installed)\b",
    re.IGNORECASE,
)


def _read_csv(path: Path) -> List[dict]:
    if not path.is_file():
        raise FileNotFoundError(f"Required analysis file does not exist: {path}")
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def _application_reference(path: Path, pages: Sequence[str]) -> str:
    document_text = "\n".join(pages[:3])
    explicit = APPLICATION_NUMBER_PATTERN.search(document_text)
    if explicit:
        return explicit.group(1).upper()
    from_name = FILENAME_REFERENCE_PATTERN.search(path.name)
    if from_name:
        return (
            f"{from_name.group('year')}/{from_name.group('number')}/"
            f"{from_name.group('type').upper()}"
        )
    return "Not identified in supplied documents"


def _site_identifier(path: Path, pages: Sequence[str]) -> str:
    text = "\n".join(pages[:8])
    property_match = re.search(
        r"\bProperty\s*:\s*(.+?)(?=\s+Proposal\s*:|\n|$)", text, re.IGNORECASE
    )
    if property_match:
        return " ".join(property_match.group(1).split()).strip(" ,;.")
    for pattern in (
        r"Genesis\s+House,\s*17\s+Godliman\s+Street",
        r"15\s*-\s*17\s+Eldon\s+Street\s*&\s*6\s+Broad\s+Street\s+Place",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return " ".join(match.group(0).split())
    title = path.stem
    title = re.sub(r"^\d{2}[_-]\d{4,5}[_-](?:FULL|FULMAJ)[_-]?", "", title, flags=re.I)
    title = re.sub(r"[-_]\d{6,}$", "", title)
    title = title.replace("_", " ").replace("-", " ").strip()
    if re.fullmatch(r"(?:ENERGY|SUSTAINABILITY) STATEMENT PART \d+", title, re.I):
        return ""
    return title


def _normalise_value(value: str) -> str:
    return " ".join(value.split()).casefold()


def _unique(values: Sequence[str]) -> List[str]:
    result = []
    seen = set()
    for value in values:
        normalised = _normalise_value(value)
        if normalised and normalised not in seen:
            seen.add(normalised)
            result.append(value)
    return result


def _solar_classification(
    pv_evidence: Sequence[dict], shading_evidence: Sequence[dict], pages_by_document: dict
) -> str:
    if pv_evidence:
        solar_pages = {
            (row["document_name"], int(row["page_number"]))
            for row in pv_evidence
            if row.get("page_number", "").isdigit()
        }
        contexts = []
        for document_name, page_number in solar_pages:
            pages = pages_by_document[document_name]
            page_text = pages[page_number - 1]
            for match in SOLAR_PV_PATTERN.finditer(page_text):
                contexts.append(page_text[max(0, match.start() - 150) : match.end() + 150])
        if any(EXPLICIT_EXISTING_PATTERN.search(text) for text in contexts):
            return "Existing solar PV"
        if any(PROPOSED_PATTERN.search(text) for text in contexts):
            return "Proposed solar PV"
        return "Solar PV mentioned but status unclear"
    if shading_evidence:
        return "Solar shading only"
    return "No solar evidence found in readable text"


def _figure_values(
    pv_evidence: Sequence[dict], pages_by_document: dict
) -> Tuple[List[str], List[str], List[str], List[str]]:
    areas, capacities, panel_counts, annual_generation = [], [], [], []
    area_entries = {}
    for row in pv_evidence:
        page_number = row.get("page_number", "")
        if not page_number.isdigit():
            continue
        text = pages_by_document[row["document_name"]][int(page_number) - 1]
        if SOLAR_PV_PATTERN.search(text):
            for match in AREA_PATTERN.finditer(text):
                value = match.group("value").replace(",", ".")
                normalised_value = f"{value} m²"
                context_start = max(0, match.start() - 100)
                context_end = min(len(text), match.end() + 100)
                area_context = text[context_start:context_end]
                is_component = bool(
                    re.search(r"\b(?:array|arrays)\s+(?:located|at)\b", area_context, re.I)
                )
                is_explicit_total = bool(
                    re.search(
                        r"\b(?:total|combined)\b.{0,40}\b(?:area|pv|photovoltaic)\b",
                        area_context,
                        re.I,
                    )
                )
                kind = "component" if is_component else "total" if is_explicit_total else "area"
                key = (kind, normalised_value)
                area_entries.setdefault(
                    key,
                    {"pages": set(), "document": row["document_name"]},
                )[
                    "pages"
                ].add(int(page_number))
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            if not SOLAR_PV_PATTERN.search(sentence):
                continue
            for match in CAPACITY_PATTERN.finditer(sentence):
                value = match.group("value").replace(",", ".")
                capacities.append(f"{value} {match.group('unit')}")
            panel_counts.extend(
                f"{match.group('count')} panels" for match in PANEL_COUNT_PATTERN.finditer(sentence)
            )
            annual_generation.extend(
                f"{match.group('value')} kWh"
                for match in ANNUAL_GENERATION_PATTERN.finditer(sentence)
            )

    component_values = [
        Decimal(value.replace(" m²", "")) for (kind, value) in area_entries if kind == "component"
    ]
    for kind, value in list(area_entries):
        if kind != "area":
            continue
        try:
            numeric_value = Decimal(value.replace(" m²", ""))
        except Exception:
            continue
        if component_values and sum(component_values, Decimal("0")) == numeric_value:
            entry = area_entries.pop((kind, value))
            area_entries[("total", value)] = entry

    # Explicit totals are listed first, then clearly identified components.
    for kind in ("total", "area", "component"):
        matching_entries = [(key, entry) for key, entry in area_entries.items() if key[0] == kind]
        for (entry_kind, value), entry in matching_entries:
            page_text = ", ".join(str(page) for page in sorted(entry["pages"]))
            if entry_kind == "total":
                areas.append(f"{value} total (page {page_text})")
            elif entry_kind == "component":
                areas.append(f"{value} component (page {page_text})")
            else:
                areas.append(value)
    return (
        _unique(areas),
        _unique(capacities),
        _unique(panel_counts),
        _unique(annual_generation),
    )


def _ocr_pages(
    document_names: Sequence[str], assessment_rows: Sequence[dict]
) -> Dict[str, List[int]]:
    required = defaultdict(set)
    for row in assessment_rows:
        if (
            row.get("document_name") in document_names
            and row.get("text_extracted", "").lower() == "false"
            and row.get("images_detected", "").lower() == "true"
            and row.get("ocr_priority", "").lower() in {"high", "medium"}
        ):
            try:
                required[row["document_name"]].add(int(row["page_number"]))
            except (KeyError, ValueError):
                continue
    return {name: sorted(pages) for name, pages in required.items()}


def _page_list(pages: Sequence[int]) -> str:
    ranges = []
    for page in pages:
        if not ranges or page > ranges[-1][1] + 1:
            ranges.append([page, page])
        else:
            ranges[-1][1] = page
    return ", ".join(f"{start}-{end}" if start != end else str(start) for start, end in ranges)


def build_application_summaries(
    input_dir: Path,
    analysis_csv: Path,
    ocr_assessment_csv: Path,
    output_csv: Path,
) -> dict:
    """Consolidate solar findings from existing analysis and local PDFs."""
    pdf_paths = sorted(
        path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() == ".pdf"
    )
    analysis_rows = _read_csv(analysis_csv)
    assessment_rows = _read_csv(ocr_assessment_csv)
    documents = []
    pages_by_document = {}
    for path in pdf_paths:
        try:
            pages = extract_pdf_pages(path)
        except Exception as error:
            raise RuntimeError(f"Could not read local PDF {path}: {error}") from error
        pages_by_document[path.name] = pages
        documents.append(
            {
                "path": path,
                "reference": _application_reference(path, pages),
                "site": _site_identifier(path, pages),
            }
        )

    grouped = defaultdict(list)
    for document in documents:
        grouped[document["reference"]].append(document)

    rows_by_document = defaultdict(list)
    for row in analysis_rows:
        if row.get("classification") in {"solar_pv", "solar_shading"}:
            rows_by_document[row.get("document_name", "")].append(row)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    totals = {
        "applications": 0,
        "documents": len(pdf_paths),
        "solar_pv_applications": 0,
        "ocr_review_required": 0,
        "output_csv": str(output_csv),
    }
    with output_csv.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for reference, group in sorted(grouped.items()):
            document_names = [document["path"].name for document in group]
            evidence_rows = [
                row
                for name in document_names
                for row in rows_by_document.get(name, [])
                if row.get("page_number", "").isdigit()
            ]
            pv_evidence = [row for row in evidence_rows if row["classification"] == "solar_pv"]
            shading_evidence = [
                row for row in evidence_rows if row["classification"] == "solar_shading"
            ]
            # Keep one evidence statement per document/page/text, not one row per match.
            pv_evidence = _unique_evidence(pv_evidence)
            shading_evidence = _unique_evidence(shading_evidence)
            classification = _solar_classification(pv_evidence, shading_evidence, pages_by_document)
            areas, capacities, panel_counts, generation = _figure_values(
                pv_evidence, pages_by_document
            )
            ocr = _ocr_pages(document_names, assessment_rows)
            relevant_docs = _unique(
                [row["document_name"] for row in pv_evidence + shading_evidence]
            )
            evidence_pages = _unique(
                [
                    f"{row['document_name']} p.{row['page_number']}"
                    for row in pv_evidence + shading_evidence
                ]
            )
            statements = []
            for row in pv_evidence + shading_evidence:
                statement = " ".join(row.get("supporting_text", "").split())
                statements.append(f"{row['document_name']} p.{row['page_number']}: {statement}")
            statements = _unique(statements)
            if ocr:
                review_details = "; ".join(
                    f"{name} pp.{_page_list(pages)}" for name, pages in sorted(ocr.items())
                )
                statements.append(
                    f"Unreadable image pages prioritized for review: {review_details}"
                )
            site = _unique([document["site"] for document in group if document["site"]])
            if not site:
                site = _unique(document["path"].name for document in group)
            writer.writerow(
                {
                    "application_reference": reference,
                    "site_document_identifier": "; ".join(site),
                    "solar_pv_classification": classification,
                    "pv_area": "; ".join(areas),
                    "pv_capacity": "; ".join(capacities),
                    "panel_count": "; ".join(panel_counts),
                    "annual_generation_kwh": "; ".join(generation),
                    "evidence_document": "; ".join(relevant_docs),
                    "evidence_page": "; ".join(evidence_pages),
                    "supporting_text": "\n".join(statements),
                    "ocr_review_required": bool(ocr),
                }
            )
            totals["applications"] += 1
            if pv_evidence:
                totals["solar_pv_applications"] += 1
            if ocr:
                totals["ocr_review_required"] += 1
    return totals


def _unique_evidence(rows: Sequence[dict]) -> List[dict]:
    seen = set()
    result = []
    for row in rows:
        key = (
            row.get("document_name", ""),
            row.get("page_number", ""),
            _normalise_value(row.get("supporting_text", "")),
        )
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def main(argv: Optional[Sequence[str]] = None) -> None:
    project_root = Path(__file__).resolve().parents[2]
    output_dir = project_root / "output"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=project_root / "input" / "solar_pdfs",
        help="Folder containing authorised local PDFs",
    )
    parser.add_argument(
        "--analysis-csv",
        type=Path,
        default=output_dir / "solar_pdf_analysis.csv",
        help="Existing solar PDF analysis results CSV",
    )
    parser.add_argument(
        "--ocr-assessment-csv",
        type=Path,
        default=output_dir / "solar_ocr_assessment.csv",
        help="Existing page-level OCR priority assessment CSV",
    )
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=output_dir / "solar_application_summaries.csv",
        help="Application-level summary output CSV",
    )
    args = parser.parse_args(argv)
    if not args.input_dir.is_dir():
        parser.error(f"Input folder does not exist: {args.input_dir}")
    result = build_application_summaries(
        args.input_dir, args.analysis_csv, args.ocr_assessment_csv, args.output_csv
    )
    print(f"Applications summarized: {result['applications']}")
    print(f"Source documents: {result['documents']}")
    print(f"Applications with solar PV evidence: {result['solar_pv_applications']}")
    print(f"Applications requiring OCR review: {result['ocr_review_required']}")
    print(f"CSV: {result['output_csv']}")


if __name__ == "__main__":
    main()
