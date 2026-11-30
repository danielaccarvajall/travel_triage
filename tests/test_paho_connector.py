"""Regression tests for PAHO epidemiological reports."""

from datetime import UTC, datetime

import pytest

from outbreak_collector.connectors.paho import (
    PahoConnector,
    PahoDocument,
    build_records,
    discover_documents,
    extract_country_evidence,
    extract_pdf_url,
)
from outbreak_collector.models import AlertStatus

MPOX_TITLE = "Epidemiological Alert - Mpox in the Americas Region - 24 November 2026"

ARBOVIRUS_TITLE = "Epidemiological Update: Dengue and Chikungunya in the Americas Region - 20 October 2026"

DOCUMENT = PahoDocument(
    title=MPOX_TITLE,
    url="https://www.paho.org/en/documents/test-mpox",
    published_at=datetime(2026, 11, 24, tzinfo=UTC),
)

PDF_URL = "https://www.paho.org/sites/default/files/test.pdf"

MPOX_TEXT = """
Summary of the situation in selected countries
In Argentina, in 2026, 24 confirmed cases of mpox
were reported.
In the United States, in 2026, 1457 cases of mpox
were reported.
Recommendations for Member States
In Brazil, surveillance should be strengthened.
References
In Mexico, 100 cases of mpox were reported in 2026.
"""


def test_document_discovery():
    html = f"""
    <a href="/en/documents/test-mpox">{MPOX_TITLE}</a>
    <a href="/en/documents/test-mpox">{MPOX_TITLE}</a>
    <a href="/en/documents/organisation">
        Organizational Chart
    </a>
    <a href="https://example.com/en/documents/test">
        {MPOX_TITLE}
    </a>
    """

    documents = discover_documents(html)

    assert len(documents) == 1
    assert documents[0].url == DOCUMENT.url
    assert documents[0].published_at == DOCUMENT.published_at


def test_pdf_discovery():
    html = f"""
    <main>
        <a href="https://example.com/test.pdf">External</a>
        <a href="{PDF_URL}">Download</a>
    </main>
    """

    assert extract_pdf_url(html) == PDF_URL


def test_missing_pdf_rejected():
    with pytest.raises(ValueError):
        extract_pdf_url("<main>No PDF</main>")


def test_mpox_country_extraction():
    evidence = extract_country_evidence(MPOX_TEXT, MPOX_TITLE, 2026)

    assert set(evidence) == {
        ("mpox", "Argentina"),
        ("mpox", "United States"),
    }


def test_disease_section_isolation():
    text = """
Summary of the dengue situation in the Americas
In Colombia, in 2026, 100 cases of dengue were reported.
In Costa Rica, in 2026, 50 cases of dengue were reported.
Summary of the chikungunya situation in the Americas
In Brazil, in 2026, 200 cases of chikungunya were reported.
In Costa Rica, in 2026, 30 cases of chikungunya were reported.
References
"""

    evidence = extract_country_evidence(text, ARBOVIRUS_TITLE, 2026)

    assert set(evidence) == {
        ("dengue", "Colombia"),
        ("dengue", "Costa Rica"),
        ("chikungunya", "Brazil"),
        ("chikungunya", "Costa Rica"),
    }


def test_historical_only_record_excluded():
    text = """
Summary of the situation in selected countries
In Argentina, in 2024, 24 cases of mpox were reported.
"""

    assert not extract_country_evidence(text, MPOX_TITLE, 2026)


def test_ambiguous_location_excluded():
    text = """
Summary of the situation in selected countries
In the Americas Region, in 2026, 100 cases of mpox
were reported.
"""

    assert not extract_country_evidence(text, MPOX_TITLE, 2026)


def test_stable_record_ids():
    first = build_records(DOCUMENT, MPOX_TEXT, PDF_URL)
    second = build_records(DOCUMENT, MPOX_TEXT, PDF_URL)

    assert len(first) == 2

    assert [r.source_item_id for r in first] == [r.source_item_id for r in second]

    assert len({r.source_item_id for r in first}) == 2


def test_conservative_status():
    records = build_records(DOCUMENT, MPOX_TEXT, PDF_URL)

    assert records

    for record in records:
        assert record.status == AlertStatus.UNKNOWN
        assert record.extra["transmission_status"] == "not_assessed"


def test_structured_disease_and_geo_matching():
    connector = PahoConnector()

    records = build_records(DOCUMENT, MPOX_TEXT, PDF_URL)

    assert records

    for record in records:
        assert connector.disease_match_inputs(record) == ("mpox", "")

        assert connector.geo_match_inputs(record) == ("", "", record.country_hints)

    assert connector.strict_country_hints
    assert not connector.listing_is_complete


def test_footnote_cleaning():
    from outbreak_collector.connectors.paho import clean_pdf_lines

    text = """
In Colombia, 100 cases of dengue were reported in 2026.
2 This subregion includes Bolivia, Colombia, Ecuador, and Peru.
4 It includes the countries and territories
of the Caribbean.
https://example.com/reference
- 2 -
Pan American Health Organization • www.paho.org • © PAHO/WHO, 2026

Cases increased during the following week.
"""

    cleaned = " ".join(clean_pdf_lines(text))

    assert "100 cases" in cleaned
    assert "Cases increased" in cleaned
    assert "Bolivia" not in cleaned
    assert "example.com" not in cleaned


def test_avian_human_and_animal_isolation():
    from outbreak_collector.connectors.paho import (
        extract_avian_evidence,
    )

    text = """
Animal outbreaks of Avian Influenza A(H5N1) in the Americas, 2026
Brazil reported seven animal outbreaks.
Canada reported 37 animal outbreaks.
Human infections with avian influenza A(H5) virus in the Americas, 2022–2026
Between January 2022 and November 2026, human infections
were reported in Canada, Chile, Ecuador and Mexico.
During October and 14 November 2026, four confirmed human cases of avian
influenza A(H5) virus infection were reported in the United States of America:
three in Washington and one in Oregon.
These were linked to exposure to infected dairy cattle.
No person-to-person transmission had been identified.
Recommendations for Member States
"""

    evidence = extract_avian_evidence(text, 2026)

    assert set(evidence) == {("avian influenza", "United States")}

    passage = evidence[("avian influenza", "United States")]

    assert "Washington" in passage
    assert "Oregon" in passage
    assert "dairy cattle" in passage
    assert "No person-to-person transmission" in passage

    assert "Brazil" not in passage
    assert "Canada" not in passage
    assert "Chile" not in passage


def test_avian_animal_only_excluded():
    from outbreak_collector.connectors.paho import (
        extract_avian_evidence,
    )

    text = """
Animal outbreaks of Avian Influenza A(H5N1) in the Americas, 2026
In Brazil, seven outbreaks were reported.
In Canada, 37 outbreaks were reported.
"""

    assert not extract_avian_evidence(text, 2026)


def test_avian_listing_typo_supported():
    html = """
<a href="/en/documents/avian-test">
Epiemiological Alert - Avian Influenza A(H5N1)
in the Americas Region - 24 November 2026
</a>
"""

    assert len(discover_documents(html)) == 1


def test_parse_returns_raw_items():
    from outbreak_collector.models import RawItem

    connector = PahoConnector()

    records = connector.parse(
        [
            (DOCUMENT, PDF_URL, MPOX_TEXT),
        ]
    )

    assert len(records) == 2
    assert all(isinstance(r, RawItem) for r in records)


def test_avian_historical_cases_excluded():
    from outbreak_collector.connectors.paho import (
        extract_avian_evidence,
    )

    text = """
Human infections with avian influenza A(H5) virus
In 2026, through epidemiological week (EW) 32,
no human cases of avian influenza A(H5) were
reported in the Americas Region.
Between 2022 and 2025, 75 human infections
with avian influenza A(H5) virus were reported in
five countries in the Americas Region
(Canada, Chile, Ecuador, Mexico, and the United States).
The most recent case was reported in November 2025.
Recommendations for Member States
"""

    assert extract_avian_evidence(text, 2026) == {}
