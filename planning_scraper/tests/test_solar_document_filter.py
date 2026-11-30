import csv
import json
from pathlib import Path

from planning_scraper.services.solar_document_filter import SolarDocumentFilter
from planning_scraper.services.solar_offline_demo import run_offline_solar_demo

FIXTURE = Path(__file__).parent / "fixtures" / "city_of_london_solar_sample.json"


def test_solar_filter_uses_title_description_and_type_with_exclusion_precedence():
    solar_filter = SolarDocumentFilter()

    title_match = solar_filter.assess(title="Photovoltaic array plan")
    description_match = solar_filter.assess(
        title="Building services report",
        description="PV panels supply a portion of the building load.",
    )
    type_match = solar_filter.assess(
        title="Roof Plan",
        document_type="Roof Plan",
    )
    excluded = solar_filter.assess(
        title="Solar shading study",
        description="Analysis of solar gain through solar control glazing.",
        document_type="Energy Statement",
    )
    mixed = solar_filter.assess(
        title="Solar shading and PV panels",
        document_type="Environmental Report",
    )

    assert title_match.classification == "direct_solar"
    assert description_match.classification == "direct_solar"
    assert type_match.classification == "potentially_relevant"
    assert excluded.classification == "not_relevant"
    assert mixed.classification == "direct_solar"


def test_solar_filter_keywords_are_configurable():
    solar_filter = SolarDocumentFilter(
        direct_keywords=("sunpower",),
        potential_document_types=("roof equipment schedule",),
        excluded_terms=("sun glare",),
    )

    assert solar_filter.assess(title="SunPower installation").is_relevant
    assert solar_filter.assess(
        document_type="Roof Equipment Schedule"
    ).classification == "potentially_relevant"
    assert not solar_filter.assess(title="Sun glare review").is_relevant


def test_offline_fixture_classifies_deduplicates_and_saves_generated_pdfs(tmp_path):
    dataset = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert dataset["simulated"] is True
    result = run_offline_solar_demo(FIXTURE, tmp_path / "offline")

    assert result["applications"] == 3
    assert result["documents_assessed"] == 12
    assert result["identified_relevant"] == 7
    assert result["excluded"] == 5
    assert result["successfully_saved"] == 7
    assert result["failures"] == 0

    csv_path = Path(result["csv_path"])
    with csv_path.open(newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 12
    assert sum(row["solar_relevance"] == "duplicate" for row in rows) == 1
    assert sum(row["solar_relevance"] == "not_relevant" for row in rows) == 4
    assert all(
        row["download_status"] == "simulated_success"
        for row in rows
        if row["solar_relevance"] in {"direct_solar", "potentially_relevant"}
    )
    assert all(
        row["download_status"] == "excluded"
        for row in rows
        if row["solar_relevance"] in {"duplicate", "not_relevant"}
    )

    pdf_paths = [
        Path(row["local_file_path"])
        for row in rows
        if row["download_status"] == "simulated_success"
    ]
    assert len(pdf_paths) == 7
    assert len(set(pdf_paths)) == 7
    for path in pdf_paths:
        assert path.is_file()
        contents = path.read_bytes()
        assert contents.startswith(b"%PDF-1.4")
        assert contents.rstrip().endswith(b"%%EOF")
        assert path.parent.parent.parent.name == "city_of_london"
        assert path.parent.parent.name == "pdfs"
