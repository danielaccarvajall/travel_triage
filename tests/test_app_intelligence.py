"""Regression tests for the experimental outbreak intelligence dashboard."""

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest


def dashboard(scenario="populated", switch_language=False):
    from datetime import date, timedelta

    import streamlit as st
    from babel import Locale

    from travel_triage.alerts import AlertPlace, OutbreakAlert
    from travel_triage.i18n import Translator
    from travel_triage.intelligence_view import render_intelligence

    def report(
        alert_id,
        source,
        country,
        disease,
        title,
        gap=0,
        url=None,
    ):
        return OutbreakAlert(
            alert_id=alert_id,
            source=source,
            source_type="official",
            confidence="high",
            disease_id=disease,
            disease_name=disease,
            severity=None,
            title=title,
            url=url or f"https://example.org/{alert_id}",
            published=date.today() - timedelta(days=gap),
            places=[
                AlertPlace(
                    country_code=country,
                    country_name=country,
                    admin1=None,
                    city=None,
                    lat=None,
                    lon=None,
                    precision="country",
                    method="source_field",
                    location_basis="stated_by_source",
                )
            ],
            alert_kind="outbreak_report",
        )

    alerts = [
        report(
            1,
            "who_don",
            "FR",
            "wnv",
            "West Nile virus infections in France",
        ),
        report(
            2,
            "ecdc",
            "FR",
            "wnv",
            "West Nile virus outbreak in France",
            gap=5,
        ),
        report(
            3,
            "who_don",
            "BR",
            "dengue",
            "Dengue outbreak in Brazil",
        ),
        report(
            4,
            "ukhsa",
            "FR",
            "wnv",
            "West Nile virus monitoring",
        ),
        report(
            5,
            "who_don",
            "FR",
            "wnv",
            "Shamonda virus in human - France",
        ),
        report(
            6,
            "who_don",
            "CA",
            "measles",
            "Measles outbreak in Canada",
            gap=200,
        ),
    ]

    if scenario == "empty":
        alerts = []

    elif scenario == "ineligible":
        alerts = [alerts[4]]

    elif scenario == "unsafe_url":
        alerts = [
            report(
                7,
                "who_don",
                "FR",
                "wnv",
                "West Nile virus infections",
                url="javascript:alert(1)",
            )
        ]

    elif scenario == "pagination":
        alerts = [
            report(
                i + 1,
                "who_don",
                "FR",
                "wnv",
                "West Nile virus infections",
                gap=i * 40,
            )
            for i in range(12)
        ]

    language = st.selectbox("Language", ["en", "fr", "ar"], key="language") if switch_language else "en"
    render_intelligence(
        alerts,
        dict(Locale.parse(language).territories),
        Translator(language),
        disease_names={"dengue": "Dengue", "measles": "Measles"},
        alerts_ok=scenario != "unavailable",
    )


def app(scenario="populated"):
    at = AppTest.from_function(
        dashboard,
        args=(scenario,),
        default_timeout=30,
    ).run()

    assert not at.exception

    return at


def captions(at):
    return " ".join(c.value for c in at.caption)


def markdown(at):
    return " ".join(m.value for m in at.markdown)


def test_dashboard_renders():
    at = app()

    assert any(h.value == "Outbreak Intelligence" for h in at.subheader)


def test_dashboard_global_counts():
    at = app()

    metrics = {m.label: m.value for m in at.metric}

    assert metrics["Candidate groups"] == "3"
    assert metrics["Multi-publisher groups"] == "1"
    assert metrics["Unique candidate reports"] == "4"


def test_dashboard_disclaims_confirmation():
    at = app()

    text = captions(at)

    assert "not confirmed outbreaks" in text
    assert "not establish independent confirmation" in text
    assert "Independent confirmation not established" in text


def test_empty_database():
    at = app("empty")

    assert any("No surveillance records" in item.value for item in at.info)


def test_unavailable_database():
    at = app("unavailable")

    assert any("could not be read" in item.value for item in at.warning)

    assert not at.metric


def test_no_eligible_candidate_groups():
    at = app("ineligible")

    assert any("No eligible candidate groups" in item.value for item in at.info)


def test_country_filter():
    at = app()

    at.selectbox(key="intel_country").set_value("FR").run()

    assert not at.exception
    assert "West Nile virus — France" in markdown(at)
    assert "Dengue — Brazil" not in markdown(at)
    assert "Matching candidate groups: 1." in captions(at)


def test_pathogen_filter():
    at = app()

    at.selectbox(key="intel_pathogen").set_value("dengue").run()

    assert not at.exception
    assert "Dengue — Brazil" in markdown(at)
    assert "West Nile virus — France" not in markdown(at)


def test_evidence_filter():
    at = app()

    at.selectbox(key="intel_evidence").set_value("multi_publisher_candidate_cluster").run()

    assert not at.exception
    assert "West Nile virus — France" in markdown(at)
    assert "Dengue — Brazil" not in markdown(at)


def test_no_matching_filters():
    at = app()

    at.selectbox(key="intel_country").set_value("FR").run()

    at.selectbox(key="intel_pathogen").set_value("dengue").run()

    assert not at.exception

    assert any("does not rule out infection risk" in item.value for item in at.info)


def test_publication_filter():
    at = app()

    assert "Measles — Canada" not in markdown(at)

    at.selectbox(key="intel_period").set_value("all").run()

    assert not at.exception
    assert "Measles — Canada" in markdown(at)


def test_candidate_and_contextual_reports():
    at = app()

    at.selectbox(key="intel_country").set_value("FR").run()

    at.checkbox[0].check().run()

    assert not at.exception

    titles = [item.value for item in at.text]

    assert "West Nile virus infections in France" in titles
    assert "West Nile virus outbreak in France" in titles
    assert "West Nile virus monitoring" in titles

    assert "Shamonda virus in human - France" not in titles

    assert "Contextual evidence" in markdown(at)
    assert "Location evidence:" in captions(at)
    assert "stated by source" in captions(at)


def test_original_source_links():
    at = app()

    at.selectbox(key="intel_country").set_value("FR").run()

    at.checkbox[0].check().run()

    assert not at.exception

    links = at.get("link_button")

    assert len(links) == 3

    assert {link.proto.url for link in links} == {
        "https://example.org/1",
        "https://example.org/2",
        "https://example.org/4",
    }


def test_unsafe_source_url_is_not_rendered():
    at = app("unsafe_url")

    at.checkbox[0].check().run()

    assert not at.exception
    assert not at.get("link_button")


def test_pagination():
    at = app("pagination")

    at.selectbox(key="intel_period").set_value("all").run()

    assert not at.exception
    assert "Matching candidate groups: 12." in captions(at)
    assert len(at.checkbox) == 10

    at.selectbox(key="intel_page").set_value(2).run()

    assert not at.exception
    assert len(at.checkbox) == 2


@pytest.mark.parametrize(
    ("language", "title", "pathogen", "source_button"),
    [
        ("fr", "Veille épidémiologique", "Virus du Nil occidental — France", "Ouvrir le rapport d’origine"),
        ("ar", "رصد التفشيات", "فيروس غرب النيل — فرنسا", "فتح التقرير الأصلي"),
    ],
)
def test_language_switch_preserves_filters_and_original_reports(language, title, pathogen, source_button):
    at = AppTest.from_function(dashboard, args=("populated", True)).run()
    at.selectbox(key="intel_country").set_value("FR")
    at.selectbox(key="intel_period").set_value(30)
    at.run()
    at.selectbox(key="language").set_value(language).run()
    assert not at.exception
    assert at.selectbox(key="intel_country").value == "FR"
    assert at.selectbox(key="intel_period").value == 30
    assert at.subheader[0].value == title
    assert pathogen in markdown(at)

    at.checkbox[0].check().run()
    assert not at.exception
    assert "West Nile virus infections in France" in [item.value for item in at.text]
    assert {link.proto.label for link in at.get("link_button")} == {source_button}
