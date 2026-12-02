"""Regression tests for epidemiological evidence roles."""

from datetime import date

import pytest

from travel_triage.alerts import OutbreakAlert
from travel_triage.evidence_roles import classify_evidence


def make_alert(
    title,
    source="ecdc",
    disease="mpox",
    kind="outbreak_report",
    severity=None,
):
    return OutbreakAlert(
        alert_id=1,
        source=source,
        source_type="official",
        confidence="high",
        disease_id=disease,
        disease_name=disease,
        severity=severity,
        title=title,
        url="https://example.org/report",
        published=date(2026, 11, 24),
        alert_kind=kind,
    )


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Expert deployment",
            "operational",
        ),
        (
            "ECDC: on Air - Episode 75 - Could bird flu become the next pandemic?",
            "educational",
        ),
        (
            "Surveillance of Mpox in the EU/EEA, monthly report",
            "surveillance_summary",
        ),
        (
            "Dengue worldwide overview",
            "surveillance_summary",
        ),
        (
            "Mpox worldwide overview",
            "surveillance_summary",
        ),
        (
            "ECDC launches new monthly mpox surveillance report",
            "surveillance_summary",
        ),
        (
            "Avian influenza A(H5N1) human cases - United States - 2024-2026",
            "surveillance_summary",
        ),
        (
            "Threat assessment brief - Ebola disease",
            "risk_assessment",
        ),
        (
            "Rapid scientific advice - Ebola disease",
            "risk_assessment",
        ),
        (
            "Ebola disease outbreak caused by Bundibugyo virus",
            "outbreak_report",
        ),
        (
            "Airport malaria in Frankfurt, Germany - 2026",
            "outbreak_report",
        ),
    ],
)
def test_document_roles(title, expected):
    result = classify_evidence(make_alert(title))

    assert result.role == expected
    assert result.event_candidate == (expected == "outbreak_report")


@pytest.mark.parametrize(
    "source",
    ["ukhsa", "paho", "nathnac", "fcdo"],
)
def test_context_sources_cannot_establish_event(source):
    result = classify_evidence(make_alert("Mpox in Brazil", source=source))

    assert not result.event_candidate


def test_who_specific_outbreak():
    result = classify_evidence(
        make_alert(
            "Middle East respiratory syndrome - Qatar",
            source="who_don",
            disease="mers",
        )
    )

    assert result.event_candidate


def test_who_global_update():
    result = classify_evidence(
        make_alert(
            "Middle East respiratory syndrome - Global update",
            source="who_don",
            disease="mers",
        )
    )

    assert not result.event_candidate


def test_travel_notice_is_contextual():
    result = classify_evidence(
        make_alert(
            "Mpox in Brazil",
            source="cdc_notices",
            kind="travel_notice",
        )
    )

    assert result.role == "travel_notice"
    assert not result.event_candidate


def test_unknown_disease_not_eligible():
    result = classify_evidence(
        make_alert(
            "Unknown pathogen outbreak",
            disease=None,
        )
    )

    assert not result.event_candidate


def test_periodic_monitoring_not_eligible():
    result = classify_evidence(
        make_alert(
            "Mpox in Europe",
            severity="Periodic monitoring",
        )
    )

    assert not result.event_candidate
