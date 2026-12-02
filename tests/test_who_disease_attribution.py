"""Regression tests for primary disease attribution in WHO reports."""

from datetime import UTC, datetime

import pytest

from outbreak_collector.connectors.who_don import WhoDonConnector
from outbreak_collector.models import RawItem


def make_item(title, text):
    return RawItem(
        source="who_don",
        source_item_id="synthetic-regression-test",
        title=title,
        url="https://www.who.int/",
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
        text=text,
    )


@pytest.mark.parametrize(
    ("title", "body", "expected"),
    [
        (
            "Shamonda virus in human - France",
            "Differential diagnosis includes West Nile virus (WNV).",
            set(),
        ),
        (
            "Hantavirus outbreak linked to cruise ship travel",
            "Transmission differs from airborne pathogens such as measles.",
            set(),
        ),
        (
            "Middle East respiratory syndrome (MERS) - Qatar",
            "Confirmed cases of MERS were reported.",
            {"mers"},
        ),
        (
            "Measles - Canada",
            "Confirmed cases of measles were reported.",
            {"measles"},
        ),
        (
            "Ebola disease caused by Bundibugyo virus - Uganda",
            "The report also discusses Marburg virus disease.",
            {"ebola"},
        ),
        (
            "Avian influenza A(H9N2) - China",
            "Human infection with avian influenza was confirmed.",
            {"h5n1"},
        ),
        (
            "Dengue and chikungunya - Brazil",
            "Both diseases were reported.",
            {"dengue", "chikungunya"},
        ),
    ],
)
def test_primary_disease_attribution(diseases, title, body, expected):
    connector = WhoDonConnector()
    item = make_item(title, body)

    match_title, match_body = connector.disease_match_inputs(item)

    matches = diseases.match(match_title, match_body)

    assert {d.id for d in matches} == expected


def test_full_report_text_preserved():
    connector = WhoDonConnector()

    body = "Epidemiological information and background context."
    item = make_item("Measles - Canada", body)

    title, matching_body = connector.disease_match_inputs(item)

    assert title == item.title
    assert matching_body == ""
    assert item.text == body
