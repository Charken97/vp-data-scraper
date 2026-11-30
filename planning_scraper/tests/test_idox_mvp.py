import csv
from pathlib import Path
from types import SimpleNamespace

from scrapy.http import HtmlResponse, Response

from planning_scraper.items.application import PlanningApplicationItem
from planning_scraper.items.document import DocumentItem
from planning_scraper.pipelines.application_filter import ApplicationFilterPipeline
from planning_scraper.pipelines.approval_filter import ApprovalStatusFilterPipeline
from planning_scraper.pipelines.csv_export import LocalCsvExportPipeline
from planning_scraper.pipelines.document_filter import DocumentFilterPipeline
from planning_scraper.pipelines.llm_filter import LLMApplicationFilterPipeline
from planning_scraper.pipelines.pdf_download import PDFDownloadPipeline
from planning_scraper.spiders.idox.idox_spider import IdoxSpider


def test_idox_search_never_schedules_more_than_max_applications():
    spider = IdoxSpider(
        council="city_of_london",
        start_date="01/01/2025",
        end_date="31/12/2025",
        max_applications=5,
    )
    results = "".join(
        f'<li class="searchresult"><a href="/case-{number}">Application</a></li>'
        for number in range(6)
    )
    body = f"{results}<a class='next' href='/next'>Next</a>"
    response = HtmlResponse(
        url="https://www.planning2.cityoflondon.gov.uk/online-applications/results",
        body=body.encode(),
        encoding="utf-8",
    )

    requests = list(
        spider.parse_search_results(response, "city_of_london", response.url)
    )

    assert len(requests) == 5
    assert spider.applications_scheduled == 5
    assert all(request.callback == spider.parse_application_summary for request in requests)


def test_pdf_is_saved_under_application_reference_and_invalid_pdf_is_rejected(tmp_path):
    pipeline = PDFDownloadPipeline()
    pipeline.output_dir = str(tmp_path)
    item = DocumentItem(
        application_reference="PLN/2025/001",
        council_name="city_of_london",
        filename="site plan.pdf",
    )
    valid_response = Response(
        url="https://example.test/document",
        status=200,
        headers={"Content-Type": "application/pdf"},
        body=b"%PDF-1.4\nminimal fixture",
    )

    path = pipeline._save_response(valid_response, item)

    assert path is not None
    assert Path(path).read_bytes().startswith(b"%PDF-")
    assert Path(path).parent == tmp_path / "city_of_london" / "pdfs" / "PLN_2025_001"

    invalid_item = DocumentItem(filename="error.pdf")
    invalid_response = Response(
        url="https://example.test/document",
        status=200,
        headers={"Content-Type": "text/html"},
        body=b"<html>not a PDF</html>",
    )

    assert pipeline._save_response(invalid_response, invalid_item) is None
    assert invalid_item["download_error"] == "Response is not a valid PDF"


def test_csv_pipeline_writes_linked_application_and_document_rows(tmp_path):
    pipeline = LocalCsvExportPipeline(str(tmp_path))
    spider = SimpleNamespace(
        council="city_of_london", is_city_of_london_test=True
    )
    pipeline.open_spider(spider)
    application = PlanningApplicationItem(
        application_reference="REF-1",
        site_address="1 Example Street",
        proposal="Alterations",
        application_type="Planning",
        status="Pending",
        decision="",
        registration_date="01/01/2025",
        decision_date="",
        application_url="https://example.test/application",
    )
    document = DocumentItem(
        application_reference="REF-1",
        filename="site-plan.pdf",
        document_type="Site plan",
        document_url="https://example.test/site-plan.pdf",
        local_path=str(tmp_path / "pdfs" / "site-plan.pdf"),
        download_status="success",
    )

    pipeline.process_item(application, spider)
    pipeline.process_item(document, spider)
    pipeline.close_spider(spider)

    output_dir = tmp_path / "city_of_london"
    with (output_dir / "applications.csv").open(
        newline="", encoding="utf-8-sig"
    ) as file:
        application_rows = list(csv.DictReader(file))
    with (output_dir / "documents.csv").open(
        newline="", encoding="utf-8-sig"
    ) as file:
        document_rows = list(csv.DictReader(file))

    assert application_rows[0]["application_reference"] == "REF-1"
    assert document_rows[0]["application_reference"] == "REF-1"
    assert document_rows[0]["download_status"] == "success"


def test_city_test_bypasses_application_and_drawing_filters():
    spider = SimpleNamespace(
        skip_application_filters=True,
        skip_document_filter=True,
    )
    application = PlanningApplicationItem(
        application_reference="REF-2",
        proposal="A non-residential proposal",
        decision="Refused",
    )
    document = DocumentItem(filename="supporting statement.pdf")

    assert ApprovalStatusFilterPipeline().process_item(application, spider) is application
    assert ApplicationFilterPipeline().process_item(application, spider) is application
    assert (
        LLMApplicationFilterPipeline(enabled=True).process_item(application, spider)
        is application
    )
    assert DocumentFilterPipeline().process_item(document, spider) is document
    assert document["matches_pattern"] is False
    assert document["solar_relevance"] == "not_relevant"
