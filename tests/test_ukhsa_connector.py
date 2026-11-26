"""Tests for the structured UKHSA Content API connector."""

import pytest

from outbreak_collector.connectors.ukhsa import (
    UkhsaConnector,
    weekly_date,
)
from outbreak_collector.models import AlertStatus


def make_report(location="Qatar", status="New"):
    return {
        "content_id": "synthetic-report-001",
        "title": ("Outbreaks under monitoring: week 46 (week ending 15 November 2026)"),
        "web_url": "https://www.gov.uk/example",
        "first_published_at": "2026-11-19T15:30:03Z",
        "public_updated_at": "2026-11-19T15:30:04Z",
        "details": {
            "body": f"""
            <table>
              <tr>
                <th>Disease or pathogen</th>
                <td>MERS-CoV</td>
              </tr>
              <tr>
                <th>Location</th>
                <td>{location}</td>
              </tr>
              <tr>
                <th>Status</th>
                <td>{status}</td>
              </tr>
              <tr>
                <th>Reporting date</th>
                <td>13 November 2026</td>
              </tr>
              <tr>
                <th>Summary</th>
                <td>
                  Cases reported in Qatar.
                  Historical cases occurred in the UK.
                </td>
              </tr>
            </table>
            """
        },
    }


def test_parse_single_country():
    connector = UkhsaConnector()
    items = connector.parse([make_report()])

    assert len(items) == 1

    item = items[0]

    assert item.source == "ukhsa"
    assert item.country_hints == ["Qatar"]
    assert item.extra["disease"] == "MERS-CoV"
    assert item.status == AlertStatus.UNKNOWN
    assert not item.extra["requires_geo_review"]


def test_multi_country_requires_review():
    connector = UkhsaConnector()

    item = connector.parse([make_report(location="Multi-country")])[0]

    assert item.country_hints == []
    assert item.extra["requires_geo_review"]
    assert not connector.accept(item, ["mers"])


def test_new_does_not_mean_active():
    connector = UkhsaConnector()

    item = connector.parse([make_report(status="New")])[0]

    assert item.status == AlertStatus.UNKNOWN


def test_update_does_not_mean_active():
    connector = UkhsaConnector()

    item = connector.parse([make_report(status="Update")])[0]

    assert item.status == AlertStatus.UNKNOWN


def test_stable_event_id():
    connector = UkhsaConnector()

    first = connector.parse([make_report()])[0]
    second = connector.parse([make_report()])[0]

    assert first.source_item_id == second.source_item_id


def test_different_locations_have_different_ids():
    connector = UkhsaConnector()

    first = connector.parse([make_report(location="Qatar")])[0]

    second = connector.parse([make_report(location="Saudi Arabia")])[0]

    assert first.source_item_id != second.source_item_id


def test_disease_required():
    connector = UkhsaConnector()
    item = connector.parse([make_report()])[0]

    assert connector.accept(item, ["mers"])
    assert not connector.accept(item, [])


def test_missing_body_raises_error():
    connector = UkhsaConnector()

    with pytest.raises(ValueError):
        connector.parse([{"details": {}}])


def test_weekly_date():
    result = weekly_date("Outbreaks under monitoring: week 46 (week ending 15 November 2026)")

    assert result.year == 2026
    assert result.month == 11
    assert result.day == 15


def test_publication_and_reporting_dates_separate():
    connector = UkhsaConnector()
    item = connector.parse([make_report()])[0]

    assert item.published_at.day == 19
    assert item.extra["reporting_date"] == "13 November 2026"


def test_url_fallback_to_base_path():
    connector = UkhsaConnector()

    report = make_report()
    report.pop("web_url")
    report["base_path"] = "/government/publications/example"

    item = connector.parse([report])[0]

    assert item.url == ("https://www.gov.uk/government/publications/example")


def test_withdrawn_report_is_ignored():
    connector = UkhsaConnector()

    report = make_report()
    report["withdrawn"] = True

    assert connector.parse([report]) == []


def test_unrecognised_table_raises_error():
    connector = UkhsaConnector()

    report = make_report()
    report["details"]["body"] = """
        <table>
            <tr><th>Unrelated field</th><td>Value</td></tr>
        </table>
    """

    with pytest.raises(ValueError):
        connector.parse([report])
