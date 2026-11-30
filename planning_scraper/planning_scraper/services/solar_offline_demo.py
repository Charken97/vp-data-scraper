"""Run a fully offline solar-document classification and PDF download simulation."""

import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

from scrapy.http import Response

from ..items.document import DocumentItem
from ..pipelines.document_filter import DocumentFilterPipeline
from ..pipelines.pdf_download import PDFDownloadPipeline

SOLAR_CSV_FIELDS = [
    "application_reference",
    "document_name",
    "document_type",
    "document_url",
    "solar_relevance",
    "selection_reason",
    "local_file_path",
    "download_status",
]


def generate_test_pdf() -> bytes:
    """Create a small valid one-page PDF without external tools or services."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def run_offline_solar_demo(dataset_path: Path, output_root: Path) -> dict:
    """Classify fixture documents and save generated PDFs without making requests."""
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not dataset.get("simulated"):
        raise ValueError("Offline demo dataset must be marked simulated")

    council = dataset.get("council", "city_of_london")
    spider = SimpleNamespace(
        council=council,
        is_city_of_london_test=True,
        skip_document_filter=True,
        _solar_document_keys=set(),
    )
    classifier = DocumentFilterPipeline()
    downloader = PDFDownloadPipeline()
    downloader.output_dir = str(output_root)
    csv_path = output_root / council / "solar_documents.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    counts = {
        "applications": len(dataset.get("applications", [])),
        "documents_assessed": 0,
        "identified_relevant": 0,
        "excluded": 0,
        "successfully_saved": 0,
        "failures": 0,
    }

    with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=SOLAR_CSV_FIELDS)
        writer.writeheader()
        for application in dataset.get("applications", []):
            app_ref = application.get("application_reference", "unknown")
            for record in application.get("documents", []):
                counts["documents_assessed"] += 1
                title = record.get("title") or ""
                item = DocumentItem(
                    application_reference=app_ref,
                    council_name=council,
                    filename=title,
                    document_title=title,
                    description=record.get("description") or "",
                    document_type=record.get("document_type") or "",
                    document_url=record.get("url") or "",
                    download_status="pending",
                )
                classifier.process_item(item, spider)
                local_path = ""

                if item.get("matches_pattern"):
                    counts["identified_relevant"] += 1
                    try:
                        synthetic_response = Response(
                            url=record.get("url") or "offline://generated-test-pdf",
                            status=200,
                            headers={b"Content-Type": b"application/pdf"},
                            body=generate_test_pdf(),
                        )
                        local_path = downloader._save_response(
                            synthetic_response, item
                        ) or ""
                        if local_path:
                            item["download_status"] = "simulated_success"
                            counts["successfully_saved"] += 1
                        else:
                            item["download_status"] = "simulated_failed"
                            counts["failures"] += 1
                    except OSError as error:
                        item["download_status"] = "simulated_failed"
                        item["download_error"] = str(error)
                        counts["failures"] += 1
                else:
                    item["download_status"] = "excluded"
                    counts["excluded"] += 1

                writer.writerow(
                    {
                        "application_reference": app_ref,
                        "document_name": title,
                        "document_type": record.get("document_type") or "",
                        "document_url": record.get("url") or "",
                        "solar_relevance": item.get("solar_relevance") or "",
                        "selection_reason": item.get("selection_reason") or "",
                        "local_file_path": local_path,
                        "download_status": item.get("download_status"),
                    }
                )

    return {**counts, "csv_path": str(csv_path)}


def main():
    project_root = Path(__file__).resolve().parents[2]
    default_dataset = (
        project_root / "tests" / "fixtures" / "city_of_london_solar_sample.json"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=default_dataset)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=project_root / "output" / "solar_offline_demo",
    )
    args = parser.parse_args()
    result = run_offline_solar_demo(args.dataset, args.output_dir)
    print("SIMULATED OFFLINE RESULTS (no portal requests were made)")
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
