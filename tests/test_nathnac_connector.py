"""Tests for the NaTHNaC outbreak surveillance connector."""

from datetime import UTC, datetime
from xml.sax.saxutils import escape

import pytest

from outbreak_collector.connectors.nathnac import (
    OUTBREAK_URL,
    NathnacConnector,
)
from outbreak_collector.models import AlertStatus, SourceAuthority


def make_feed(*entries):
    items = []

    for title, summary, date in entries:
        items.append(
            f"""
            <item>
                <title>{escape(title)}</title>
                <description>{escape(summary)}</description>
                <pubDate>{escape(date)}</pubDate>
            </item>
            """
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        "<title>Travel Health Pro</title>"
        "<link>https://travelhealthpro.org.uk/outbreaks</link>"
        "<description>Outbreak surveillance</description>" + "".join(items) + "</channel></rss>"
    ).encode()


DATE = "Wed, 25 Nov 2026 00:00:00 +0000"


def test_parse_single_country():
    connector = NathnacConnector()

    items = connector.parse(make_feed(("Zika in Brazil", "Cases reported in Brazil.", DATE)))

    assert len(items) == 1

    item = items[0]

    assert item.source == "nathnac"
    assert item.title == "Zika in Brazil"
    assert item.country_hints == ["Brazil"]
    assert item.extra["disease"] == "Zika"
    assert item.url == OUTBREAK_URL
    assert item.published_at == datetime(2026, 11, 25, tzinfo=UTC)


def test_unknown_verification_and_status():
    connector = NathnacConnector()

    item = connector.parse(make_feed(("Measles in USA", "Cases reported.", DATE)))[0]

    assert item.status == AlertStatus.UNKNOWN
    assert item.extra["verification_status"] == "unknown"
    assert connector.source_authority == SourceAuthority.SECONDARY


def test_stable_record_id():
    connector = NathnacConnector()

    feed = make_feed(("Cholera in Zambia", "Cases reported.", DATE))

    first = connector.parse(feed)[0]
    second = connector.parse(feed)[0]

    assert first.source_item_id == second.source_item_id


def test_distinct_countries():
    connector = NathnacConnector()

    items = connector.parse(
        make_feed(
            ("Zika in Brazil", "Cases reported.", DATE),
            ("Zika in Argentina", "Cases reported.", DATE),
        )
    )

    assert len(items) == 2
    assert items[0].source_item_id != items[1].source_item_id


def test_duplicate_entries():
    connector = NathnacConnector()

    entry = ("Zika in Brazil", "Cases reported.", DATE)

    items = connector.parse(make_feed(entry, entry))

    assert len(items) == 1


def test_distinct_publication_dates():
    connector = NathnacConnector()

    items = connector.parse(
        make_feed(
            ("Zika in Brazil", "Cases reported.", DATE),
            (
                "Zika in Brazil",
                "Updated case count.",
                "Thu, 26 Nov 2026 00:00:00 +0000",
            ),
        )
    )

    assert len(items) == 2
    assert items[0].source_item_id != items[1].source_item_id


def test_ambiguous_country_rejected():
    connector = NathnacConnector()

    with pytest.raises(ValueError, match="No supported"):
        connector.parse(
            make_feed(
                (
                    "Cholera in Zambia and Zimbabwe",
                    "Cases reported.",
                    DATE,
                )
            )
        )


def test_invalid_title_rejected():
    connector = NathnacConnector()

    with pytest.raises(ValueError, match="No supported"):
        connector.parse(make_feed(("General travel advice", "Advice.", DATE)))


def test_disease_isolation():
    connector = NathnacConnector()

    item = connector.parse(
        make_feed(
            (
                "Zika in Brazil",
                "Zika cases and historical dengue cases.",
                DATE,
            )
        )
    )[0]

    assert connector.disease_match_inputs(item) == ("Zika", "")


def test_geographical_isolation():
    connector = NathnacConnector()

    item = connector.parse(
        make_feed(
            (
                "Measles in USA",
                "Cases in USA. Previous outbreaks in France.",
                DATE,
            )
        )
    )[0]

    assert connector.strict_country_hints is True

    assert connector.geo_match_inputs(item) == (
        "",
        "",
        ["USA"],
    )


def test_empty_feed():
    connector = NathnacConnector()

    with pytest.raises(ValueError, match="no entries"):
        connector.parse(make_feed())


def test_invalid_feed():
    connector = NathnacConnector()

    with pytest.raises(ValueError):
        connector.parse(b"<invalid")
