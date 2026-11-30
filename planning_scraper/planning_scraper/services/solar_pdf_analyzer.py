"""Extract solar-energy findings and explicit capacity values from local PDFs."""

import csv
import re
import shutil
import subprocess
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence

SOLAR_PV_PATTERN = re.compile(
    r"\b(?:photovoltaic(?:s)?|solar\s+(?:pv|panels?|array|farm)|pv\s+panels?)\b",
    re.IGNORECASE,
)
SOLAR_THERMAL_PATTERN = re.compile(r"\bsolar\s+(?:thermal|hot\s+water)\b", re.IGNORECASE)
SOLAR_SHADING_PATTERN = re.compile(r"\bsolar\s+(?:shading|control\s+glazing)\b", re.IGNORECASE)
SOLAR_GAIN_PATTERN = re.compile(r"\bsolar\s+gain\b", re.IGNORECASE)
CAPACITY_PATTERN = re.compile(r"\b(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>kWp|MWp)\b", re.IGNORECASE)
SENTENCE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+|\n+")
FINDING_CSV_FIELDS = [
    "document_name",
    "page_number",
    "classification",
    "capacity_value",
    "capacity_unit",
    "supporting_text",
    "extraction_status",
]


def _decode_pdf_string(raw: bytes) -> str:
    """Decode a basic PDF literal/hex string without assuming a document font."""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _extract_text_strings(content: bytes) -> str:
    """Read basic literal and hexadecimal strings from PDF text objects."""
    text = []
    for text_object in re.findall(rb"\bBT\b(.*?)\bET\b", content, re.DOTALL):
        index = 0
        while index < len(text_object):
            char = text_object[index]
            if char == ord("("):
                index += 1
                depth = 1
                value = bytearray()
                while index < len(text_object) and depth:
                    char = text_object[index]
                    if char == ord("\\") and index + 1 < len(text_object):
                        index += 1
                        escaped = text_object[index]
                        escapes = {
                            ord("n"): b"\n",
                            ord("r"): b"\r",
                            ord("t"): b"\t",
                            ord("b"): b"\b",
                            ord("f"): b"\f",
                        }
                        if escaped in escapes:
                            value.extend(escapes[escaped])
                        elif escaped in (ord("("), ord(")"), ord("\\")):
                            value.append(escaped)
                        elif escaped in (ord("\n"), ord("\r")):
                            if escaped == ord("\r") and index + 1 < len(text_object):
                                if text_object[index + 1] == ord("\n"):
                                    index += 1
                        else:
                            value.append(escaped)
                    elif char == ord("("):
                        depth += 1
                        value.append(char)
                    elif char == ord(")"):
                        depth -= 1
                        if depth:
                            value.append(char)
                    else:
                        value.append(char)
                    index += 1
                text.append(_decode_pdf_string(bytes(value)))
                continue
            if char == ord("<") and index + 1 < len(text_object):
                if text_object[index + 1] != ord("<"):
                    end = text_object.find(b">", index + 1)
                    if end >= 0:
                        hex_value = re.sub(rb"\s+", b"", text_object[index + 1 : end])
                        if len(hex_value) % 2:
                            hex_value += b"0"
                        try:
                            text.append(_decode_pdf_string(bytes.fromhex(hex_value.decode())))
                        except ValueError:
                            pass
                        index = end + 1
                        continue
            index += 1
        text.append("\n")
    return " ".join(text)


def _basic_pdf_pages(pdf_path: Path) -> List[str]:
    """Fallback extractor for simple PDFs when no PDF library/tool is installed."""
    content = pdf_path.read_bytes()
    if not content.startswith(b"%PDF-"):
        raise ValueError("File does not have a PDF header")
    objects: Dict[int, bytes] = {}
    for match in re.finditer(rb"(?m)(\d+)\s+\d+\s+obj\b(.*?)endobj", content, re.DOTALL):
        objects[int(match.group(1))] = match.group(2)

    page_text = []
    for object_data in objects.values():
        if not re.search(rb"/Type\s*/Page\b", object_data):
            continue
        references = re.search(rb"/Contents\s+(\d+)\s+\d+\s+R", object_data)
        if not references:
            page_text.append("")
            continue
        stream_object = objects.get(int(references.group(1)), b"")
        stream_match = re.search(rb"\bstream\r?\n(.*?)\r?\nendstream", stream_object, re.DOTALL)
        if not stream_match:
            page_text.append("")
            continue
        stream = stream_match.group(1)
        if b"/FlateDecode" in stream_object:
            try:
                stream = zlib.decompress(stream)
            except zlib.error:
                page_text.append("")
                continue
        page_text.append(_extract_text_strings(stream))
    if not page_text:
        raise ValueError("No readable PDF pages were found")
    return page_text


def extract_pdf_pages(pdf_path: Path) -> List[str]:
    """Extract page text with installed pypdf/pdftotext, then a limited stdlib fallback."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        return [page.extract_text() or "" for page in reader.pages]
    except ImportError:
        pass

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        result = subprocess.run(
            [pdftotext, "-layout", str(pdf_path), "-"],
            check=True,
            capture_output=True,
            timeout=120,
        )
        pages = result.stdout.decode("utf-8", errors="replace").split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        return pages or [""]

    return _basic_pdf_pages(pdf_path)


def _contains_raster_image(resources, seen=None) -> bool:
    """Check page resources for raster image XObjects, including nested forms."""
    if resources is None:
        return False
    seen = seen if seen is not None else set()
    if hasattr(resources, "get_object"):
        resources = resources.get_object()
    xobjects = resources.get("/XObject")
    if xobjects is None:
        return False

    if hasattr(xobjects, "get_object"):
        xobjects = xobjects.get_object()
    for reference in xobjects.values():
        obj = reference.get_object() if hasattr(reference, "get_object") else reference
        identity = id(obj)
        if identity in seen:
            continue
        seen.add(identity)
        subtype = obj.get("/Subtype")
        if str(subtype) == "/Image":
            return True
        if str(subtype) == "/Form" and _contains_raster_image(obj.get("/Resources"), seen):
            return True
    return False


def _page_image_flags(pdf_path: Path, page_count: int) -> List[Optional[bool]]:
    """Return image presence per page; None means the image check was inconclusive."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return [None] * page_count

    try:
        reader = PdfReader(str(pdf_path))
    except Exception:
        return [None] * page_count

    flags = []
    for page in reader.pages:
        try:
            flags.append(_contains_raster_image(page.get("/Resources")))
        except Exception:
            flags.append(None)
    return flags


def _classify_solar_text(text: str) -> List[str]:
    """Return all categories present so incidental and PV references can coexist."""
    classifications = []
    if SOLAR_PV_PATTERN.search(text):
        classifications.append("solar_pv")
    if SOLAR_THERMAL_PATTERN.search(text):
        classifications.append("solar_thermal")
    if SOLAR_SHADING_PATTERN.search(text):
        classifications.append("solar_shading")
    if SOLAR_GAIN_PATTERN.search(text):
        classifications.append("solar_gain")
    return classifications


def analyse_page_text(document_name: str, page_number: int, text: str) -> List[dict]:
    """Return one finding per solar-related sentence and explicit PV capacity."""
    findings = []
    for sentence in SENTENCE_SPLIT_PATTERN.split(text):
        sentence = " ".join(sentence.split())
        classifications = _classify_solar_text(sentence)
        if not classifications:
            continue

        for classification in classifications:
            capacities = (
                list(CAPACITY_PATTERN.finditer(sentence)) if classification == "solar_pv" else []
            )
            if capacities:
                for capacity in capacities:
                    findings.append(
                        {
                            "document_name": document_name,
                            "page_number": page_number,
                            "classification": classification,
                            "capacity_value": capacity.group("value").replace(",", "."),
                            "capacity_unit": capacity.group("unit"),
                            "supporting_text": sentence,
                            "extraction_status": "text_extracted",
                        }
                    )
            else:
                findings.append(
                    {
                        "document_name": document_name,
                        "page_number": page_number,
                        "classification": classification,
                        "capacity_value": "",
                        "capacity_unit": "",
                        "supporting_text": sentence,
                        "extraction_status": "text_extracted",
                    }
                )
    return findings


def analyse_pdf(pdf_path: Path) -> List[dict]:
    """Analyse a single local PDF; return a clear OCR-required row if no text exists."""
    findings, _ = _analyse_pdf_with_metrics(pdf_path)
    return findings


def _analyse_pdf_with_metrics(pdf_path: Path) -> tuple[List[dict], dict]:
    try:
        pages = extract_pdf_pages(pdf_path)
    except Exception as error:
        return (
            [
                {
                    "document_name": pdf_path.name,
                    "page_number": "",
                    "classification": "analysis_error",
                    "capacity_value": "",
                    "capacity_unit": "",
                    "supporting_text": str(error),
                    "extraction_status": "failed",
                }
            ],
            {
                "pages_processed": 0,
                "pages_readable": 0,
                "pages_ocr_candidate": 0,
                "pages_no_text_unconfirmed": 0,
                "pages_image_check_inconclusive": 0,
                "extraction_errors": 1,
            },
        )

    findings = []
    metrics = {
        "pages_processed": len(pages),
        "pages_readable": 0,
        "pages_ocr_candidate": 0,
        "pages_no_text_unconfirmed": 0,
        "pages_image_check_inconclusive": 0,
        "extraction_errors": 0,
    }
    image_flags = _page_image_flags(pdf_path, len(pages))
    for page_number, text in enumerate(pages, start=1):
        if text.strip():
            metrics["pages_readable"] += 1
            findings.extend(analyse_page_text(pdf_path.name, page_number, text))
        else:
            image_flag = image_flags[page_number - 1] if page_number <= len(image_flags) else None
            if image_flag is True:
                status = "ocr_candidate_image_content"
                metrics["pages_ocr_candidate"] += 1
                reason = "No embedded text extracted; raster image content detected"
            elif image_flag is False:
                status = "no_text_no_image_detected"
                metrics["pages_no_text_unconfirmed"] += 1
                reason = "No embedded text or raster image XObject detected"
            else:
                status = "image_check_inconclusive"
                metrics["pages_image_check_inconclusive"] += 1
                reason = "No text extracted; image presence could not be determined"
            findings.append(
                {
                    "document_name": pdf_path.name,
                    "page_number": page_number,
                    "classification": "no_text",
                    "capacity_value": "",
                    "capacity_unit": "",
                    "supporting_text": reason,
                    "extraction_status": status,
                }
            )
    return findings, metrics


def analyse_folder(input_dir: Path, output_csv: Path) -> dict:
    """Analyse all PDFs recursively in a designated local input folder."""
    pdf_paths = sorted(
        path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() == ".pdf"
    )
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    totals = {
        "documents_analysed": len(pdf_paths),
        "pages_processed": 0,
        "pages_readable": 0,
        "pages_ocr_candidate": 0,
        "pages_no_text_unconfirmed": 0,
        "pages_image_check_inconclusive": 0,
        "extraction_errors": 0,
        "solar_pv_references": 0,
        "solar_shading_references": 0,
        "capacities_extracted": 0,
        "findings_written": 0,
    }
    with output_csv.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=FINDING_CSV_FIELDS)
        writer.writeheader()
        for pdf_path in pdf_paths:
            findings, metrics = _analyse_pdf_with_metrics(pdf_path)
            for key, value in metrics.items():
                totals[key] += value
            for finding in findings:
                writer.writerow(finding)
                totals["findings_written"] += 1
                if finding["classification"] == "solar_pv":
                    totals["solar_pv_references"] += 1
                elif finding["classification"] == "solar_shading":
                    totals["solar_shading_references"] += 1
                if finding["capacity_value"]:
                    totals["capacities_extracted"] += 1
    totals["output_csv"] = str(output_csv)
    return totals


def main(argv: Optional[Sequence[str]] = None) -> None:
    import argparse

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
        default=project_root / "output" / "solar_pdf_analysis.csv",
        help="CSV path for solar findings",
    )
    args = parser.parse_args(argv)
    if not args.input_dir.is_dir():
        parser.error(f"Input folder does not exist: {args.input_dir}")
    result = analyse_folder(args.input_dir, args.output_csv)
    for key, label in (
        ("documents_analysed", "Documents analysed"),
        ("pages_processed", "Pages processed"),
        ("pages_readable", "Pages successfully read"),
        ("pages_ocr_candidate", "Pages with images and OCR candidate"),
        ("pages_no_text_unconfirmed", "Pages with no text/image detected"),
        ("pages_image_check_inconclusive", "Pages with inconclusive image check"),
        ("solar_pv_references", "Solar PV references"),
        ("solar_shading_references", "Solar shading references"),
        ("capacities_extracted", "Capacities extracted"),
        ("extraction_errors", "Extraction errors"),
        ("findings_written", "Findings written"),
    ):
        print(f"{label}: {result[key]}")
    print(f"CSV: {result['output_csv']}")


if __name__ == "__main__":
    main()
