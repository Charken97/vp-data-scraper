import csv
import zlib

from planning_scraper.services.solar_application_summary import (
    _figure_values,
    _solar_classification,
    build_application_summaries,
)
from planning_scraper.services.solar_ocr_assessment import assess_folder, assess_pdf
from planning_scraper.services.solar_pdf_analyzer import (
    analyse_folder,
    analyse_page_text,
    analyse_pdf,
    extract_pdf_pages,
)


def make_test_pdf(pages, include_image=False):
    font_object = 3 + 2 * len(pages)
    image_object = font_object + 1
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids ["
        + b" ".join(f"{3 + page * 2} 0 R".encode() for page in range(len(pages)))
        + f"] /Count {len(pages)} >>".encode(),
    ]
    for index, (text, compress) in enumerate(pages):
        page_object = 3 + index * 2
        content_object = page_object + 1
        resources = f"/Font << /F1 {font_object} 0 R >>"
        if include_image:
            resources += f" /XObject << /Im0 {image_object} 0 R >>"
        stream = f"BT /F1 12 Tf ({text}) Tj ET".encode("latin-1")
        filter_part = ""
        if compress:
            stream = zlib.compress(stream)
            filter_part = " /Filter /FlateDecode"
        objects.extend(
            [
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << {resources} >> "
                    f"/Contents {content_object} 0 R >>"
                ).encode(),
                (
                    f"<< /Length {len(stream)}{filter_part} >>\nstream\n".encode()
                    + stream
                    + b"\nendstream"
                ),
            ]
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    if include_image:
        objects.append(
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
            b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\n"
            b"stream\n\x00\nendstream"
        )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(body + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return bytes(pdf)


def test_extracts_simulated_pdf_page_text_and_explicit_capacities(tmp_path):
    pdf = tmp_path / "solar-capacity.pdf"
    pdf.write_bytes(
        make_test_pdf(
            [
                ("A rooftop solar PV system has a capacity of 24.5 kWp.", False),
                ("A photovoltaic array is rated at 0.8 MWp.", True),
            ]
        )
    )

    pages = extract_pdf_pages(pdf)
    findings = analyse_pdf(pdf)

    assert len(pages) == 2
    assert "24.5 kWp" in pages[0]
    assert "0.8 MWp" in pages[1]
    assert [
        (row["page_number"], row["capacity_value"], row["capacity_unit"]) for row in findings
    ] == [
        (1, "24.5", "kWp"),
        (2, "0.8", "MWp"),
    ]
    assert all(row["classification"] == "solar_pv" for row in findings)
    assert all(row["supporting_text"] for row in findings)


def test_distinguishes_thermal_shading_gain_and_pv_without_inventing_capacity():
    findings = analyse_page_text(
        "mixed.pdf",
        3,
        "Solar thermal collectors provide hot water. "
        "Solar shading controls glare and solar gain affects the facade. "
        "Photovoltaic panels are proposed.",
    )

    assert [row["classification"] for row in findings] == [
        "solar_thermal",
        "solar_shading",
        "solar_gain",
        "solar_pv",
    ]
    assert all(row["capacity_value"] == "" for row in findings)
    assert all(row["capacity_unit"] == "" for row in findings)
    assert all(row["page_number"] == 3 for row in findings)


def test_scanned_like_pdf_is_marked_as_needing_ocr_and_folder_exports_csv(tmp_path):
    input_dir = tmp_path / "authorised_pdfs"
    input_dir.mkdir()
    pdf = input_dir / "scanned.pdf"
    pdf.write_bytes(make_test_pdf([("", False)], include_image=True))
    output_csv = tmp_path / "results.csv"

    assert analyse_pdf(pdf)[0]["extraction_status"] == "ocr_candidate_image_content"
    result = analyse_folder(input_dir, output_csv)

    assert result["documents_analysed"] == 1
    assert result["pages_processed"] == 1
    assert result["pages_readable"] == 0
    assert result["pages_ocr_candidate"] == 1
    with output_csv.open(newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1
    assert rows[0]["document_name"] == "scanned.pdf"
    assert rows[0]["extraction_status"] == "ocr_candidate_image_content"


def test_module_main_reports_page_summary(tmp_path, capsys):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "sample.pdf").write_bytes(
        make_test_pdf([("A solar PV array is proposed.", False)])
    )
    output_csv = tmp_path / "findings.csv"

    from planning_scraper.services.solar_pdf_analyzer import main

    main(["--input-dir", str(input_dir), "--output-csv", str(output_csv)])

    output = capsys.readouterr().out
    assert "Pages processed: 1" in output
    assert "Pages successfully read: 1" in output
    assert "Solar PV references: 1" in output
    assert output_csv.is_file()


def test_ocr_assessment_prioritises_pv_layout_and_exports_page_details(tmp_path):
    pdf = tmp_path / "energy-statement.pdf"
    pdf.write_bytes(
        make_test_pdf(
            [
                ("Roof plan and PV layout are shown on the following sheet.", False),
                ("", False),
                ("Appendix D: Energy Model Data - Be green", False),
                ("", False),
            ],
            include_image=True,
        )
    )
    output_csv = tmp_path / "assessment.csv"

    records = assess_pdf(pdf)
    result = assess_folder(tmp_path, output_csv)

    assert records[1]["text_extracted"] is False
    assert records[1]["images_detected"] is True
    assert records[1]["likely_document_page_type"] == (
        "Roof plan / PV layout / renewable energy schedule"
    )
    assert records[1]["ocr_priority"] == "high"
    assert records[3]["likely_document_page_type"] == ("Energy model calculations (Be Green)")
    assert records[3]["ocr_priority"] == "medium"
    assert result["pages_assessed"] == 4
    assert result["ocr_candidates"] == 2
    with output_csv.open(newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 4
    assert rows[1]["reason_for_prioritisation"]


def test_application_summary_groups_documents_and_preserves_evidence(tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    pdfs = {
        "25_12345_FULL-main.pdf": [
            (
                "Application Number: 25/12345/FULL Property: Test House "
                "Proposal: Proposed installation of 10 solar photovoltaic panels "
                "covering 20 m2 with annual generation of 15,000 kWh per year.",
                False,
            ),
            ("", False),
        ],
        "25_12345_FULL-appendix.pdf": [("Photovoltaic panels are proposed for roof areas.", False)],
        "25_22222_FULL-unclear.pdf": [
            (
                "Application Number: 25/22222/FULL Property: Unclear Site "
                "Proposal: Planning permission was granted; PV panels are shown "
                "on the approved drawings.",
                False,
            )
        ],
        "25_33333_LBC-shading.pdf": [
            (
                "Application Number: 25/33333/LBC Property: Shading Site "
                "Proposal: Reduce the size of solar shading fins.",
                False,
            )
        ],
        "25_44444_FULL-existing.pdf": [
            (
                "Application Number: 25/44444/FULL Property: Existing Site "
                "Existing photovoltaic panels have already been installed.",
                False,
            )
        ],
    }
    for name, pages in pdfs.items():
        (input_dir / name).write_bytes(
            make_test_pdf(pages, include_image=name == "25_12345_FULL-main.pdf")
        )

    analysis_csv = tmp_path / "solar_pdf_analysis.csv"
    analysis_rows = [
        ("25_12345_FULL-main.pdf", 1, "solar_pv", "20 m2 and annual generation..."),
        ("25_12345_FULL-appendix.pdf", 1, "solar_pv", "Photovoltaic panels are proposed"),
        ("25_22222_FULL-unclear.pdf", 1, "solar_pv", "PV panels are shown"),
        ("25_33333_LBC-shading.pdf", 1, "solar_shading", "solar shading fins"),
        ("25_44444_FULL-existing.pdf", 1, "solar_pv", "Existing photovoltaic panels"),
    ]
    with analysis_csv.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "document_name",
                "page_number",
                "classification",
                "capacity_value",
                "capacity_unit",
                "supporting_text",
                "extraction_status",
            ],
        )
        writer.writeheader()
        for name, page, classification, text in analysis_rows:
            writer.writerow(
                {
                    "document_name": name,
                    "page_number": page,
                    "classification": classification,
                    "supporting_text": text,
                }
            )
    ocr_csv = tmp_path / "solar_ocr_assessment.csv"
    with ocr_csv.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "document_name",
                "page_number",
                "text_extracted",
                "images_detected",
                "likely_document_page_type",
                "ocr_priority",
                "reason_for_prioritisation",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "document_name": "25_12345_FULL-main.pdf",
                "page_number": 2,
                "text_extracted": False,
                "images_detected": True,
                "ocr_priority": "medium",
            }
        )
    output_csv = tmp_path / "summaries.csv"

    result = build_application_summaries(input_dir, analysis_csv, ocr_csv, output_csv)

    assert result["applications"] == 4
    assert result["documents"] == 5
    with output_csv.open(newline="", encoding="utf-8-sig") as file:
        rows = {row["application_reference"]: row for row in csv.DictReader(file)}
    assert len(rows) == 4
    proposed = rows["25/12345/FULL"]
    assert proposed["solar_pv_classification"] == "Proposed solar PV"
    assert proposed["pv_area"] == "20 m²"
    assert proposed["panel_count"] == "10 panels"
    assert proposed["annual_generation_kwh"] == "15,000 kWh"
    assert proposed["pv_capacity"] == ""
    assert "25_12345_FULL-main.pdf p.1" in proposed["evidence_page"]
    assert proposed["ocr_review_required"] == "True"
    assert rows["25/22222/FULL"]["solar_pv_classification"] == (
        "Solar PV mentioned but status unclear"
    )
    assert rows["25/33333/LBC"]["solar_pv_classification"] == "Solar shading only"
    assert rows["25/44444/FULL"]["solar_pv_classification"] == "Existing solar PV"


def test_repeated_pv_area_is_deduplicated():
    evidence = [
        {"document_name": "proposal.pdf", "page_number": "28"},
        {"document_name": "proposal.pdf", "page_number": "47"},
    ]
    repeated_pages = ["opening"] * 47
    repeated_pages[27] = "The installation of 44m2 of solar photovoltaics is proposed."
    repeated_pages[46] = "A 44m2 area of solar photovoltaics has been proposed."
    pages = {"proposal.pdf": repeated_pages}

    areas, _, _, _ = _figure_values(evidence, pages)

    assert areas == ["44 m²"]


def test_total_pv_area_is_prioritised_and_components_retained():
    evidence = [
        {"document_name": "energy.pdf", "page_number": "5"},
        {"document_name": "energy.pdf", "page_number": "28"},
    ]
    energy_pages = ["opening"] * 28
    energy_pages[4] = "52.2m2 of solar photovoltaics will be integrated."
    energy_pages[27] = (
        "18m2 solar photovoltaic array located on level 08. "
        "34.2m2 solar photovoltaic array located on level 09."
    )
    pages = {"energy.pdf": energy_pages}

    areas, _, _, _ = _figure_values(evidence, pages)

    assert areas == [
        "52.2 m² total (page 5)",
        "18 m² component (page 28)",
        "34.2 m² component (page 28)",
    ]


def test_pv_status_and_shading_false_positive_classifications():
    pv_pages = {"unclear.pdf": ["PV panels are shown on approved drawings."]}
    pv_evidence = [{"document_name": "unclear.pdf", "page_number": "1"}]
    assert (
        _solar_classification(pv_evidence, [], pv_pages) == "Solar PV mentioned but status unclear"
    )

    shading_evidence = [
        {
            "document_name": "shading.pdf",
            "page_number": "4",
            "classification": "solar_shading",
        }
    ]
    assert (
        _solar_classification([], shading_evidence, {"shading.pdf": ["Solar shading fins."]})
        == "Solar shading only"
    )


def test_reports_invalid_pdf_as_analysis_error(tmp_path):
    invalid_pdf = tmp_path / "invalid.pdf"
    invalid_pdf.write_bytes(b"not a PDF")

    finding = analyse_pdf(invalid_pdf)[0]

    assert finding["classification"] == "analysis_error"
    assert finding["extraction_status"] == "failed"
