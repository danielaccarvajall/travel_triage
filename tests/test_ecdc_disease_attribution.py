"""Regression tests for ECDC disease attribution."""

from datetime import UTC, datetime

import pytest

from outbreak_collector.connectors.ecdc import EcdcConnector
from outbreak_collector.models import RawItem


@pytest.mark.parametrize(
    ("title", "body", "expected"),
    [
        (
            "Expert deployment",
            "Experts were deployed to Nigeria to support Ebola preparedness.",
            set(),
        ),
        (
            "  EXPERT DEPLOYMENT  ",
            "Ebola preparedness activities in Uganda.",
            set(),
        ),
        (
            "Ebola disease outbreak in Uganda",
            "Confirmed Ebola cases were reported.",
            {"ebola"},
        ),
        (
            "Avian influenza A(H9N2) - China",
            "Human infections were reported.",
            {"h5n1"},
        ),
        (
            "Seasonal surveillance of West Nile Virus infections",
            "Human infections were reported in France.",
            {"wnv"},
        ),
    ],
)
def test_ecdc_disease_attribution(diseases, title, body, expected):
    connector = EcdcConnector()

    item = RawItem(
        source="ecdc",
        source_item_id="synthetic-test",
        title=title,
        url="https://www.ecdc.europa.eu/",
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
        text=body,
    )

    match_title, match_body = connector.disease_match_inputs(item)

    assert {d.id for d in diseases.match(match_title, match_body)} == expected

    assert item.text == body
