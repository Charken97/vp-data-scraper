"""Write application and document metadata to separate local CSV files."""

import csv
import logging
from pathlib import Path

from ..items.application import PlanningApplicationItem
from ..items.document import DocumentItem
from ..utils.text_cleaner import clean_filename

APPLICATION_FIELDS = [
    "application_reference",
    "site_address",
    "proposal",
    "application_type",
    "status",
    "decision",
    "registration_date",
    "decision_date",
    "application_url",
]

DOCUMENT_FIELDS = [
    "application_reference",
    "filename",
    "document_type",
    "document_url",
    "local_path",
    "download_status",
    "solar_relevance",
    "selection_reason",
]


class LocalCsvExportPipeline:
    """Export all parsed applications and document download outcomes locally."""

    def __init__(self, output_root="output"):
        self.output_root = Path(output_root)
        self.logger = logging.getLogger(__name__)
        self.enabled = False
        self.application_file = None
        self.document_file = None
        self.application_writer = None
        self.document_writer = None

    @classmethod
    def from_crawler(cls, crawler):
        return cls(output_root=crawler.settings.get("PDF_OUTPUT_DIR", "output"))

    def open_spider(self, spider):
        if not getattr(spider, "is_city_of_london_test", False):
            return

        self.enabled = True
        council = getattr(spider, "council", None) or "all"
        council = clean_filename(council) or "all"
        output_dir = self.output_root / council
        output_dir.mkdir(parents=True, exist_ok=True)

        self.application_file = (output_dir / "applications.csv").open(
            "w", newline="", encoding="utf-8-sig"
        )
        self.document_file = (output_dir / "documents.csv").open(
            "w", newline="", encoding="utf-8-sig"
        )
        self.application_writer = csv.DictWriter(
            self.application_file, fieldnames=APPLICATION_FIELDS, extrasaction="ignore"
        )
        self.document_writer = csv.DictWriter(
            self.document_file, fieldnames=DOCUMENT_FIELDS, extrasaction="ignore"
        )
        self.application_writer.writeheader()
        self.document_writer.writeheader()

    def process_item(self, item, spider):
        if not self.enabled:
            return item

        if isinstance(item, PlanningApplicationItem):
            missing = [
                field for field in APPLICATION_FIELDS if not item.get(field)
            ]
            if missing:
                self.logger.warning(
                    "Application %s has missing metadata: %s",
                    item.get("application_reference") or "(unknown reference)",
                    ", ".join(missing),
                )
            self.application_writer.writerow(
                {field: item.get(field) or "" for field in APPLICATION_FIELDS}
            )
        elif isinstance(item, DocumentItem):
            self.document_writer.writerow(
                {
                    "application_reference": item.get("application_reference") or "",
                    "filename": item.get("filename") or "",
                    "document_type": item.get("document_type") or "",
                    "document_url": item.get("document_url") or "",
                    "local_path": item.get("local_path") or "",
                    "download_status": item.get("download_status") or "not_attempted",
                    "solar_relevance": item.get("solar_relevance") or "",
                    "selection_reason": item.get("selection_reason") or "",
                }
            )
        return item

    def close_spider(self, spider):
        if self.application_file:
            self.application_file.close()
        if self.document_file:
            self.document_file.close()
