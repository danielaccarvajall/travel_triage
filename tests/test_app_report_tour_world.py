"""Clinical note, guided demo and worldwide map: built without Streamlit."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

# The map and the PDF need the app extras (pip install -e ".[app]"). Without
# them this module is skipped, like the other map tests, instead of stopping
# the whole test run.
pytest.importorskip("folium")
pytest.importorskip("fpdf")

from app_helpers import TODAY, ago, alert  # noqa: E402

from travel_triage.followup import follow_ups  # noqa: E402
from travel_triage.i18n import Translator  # noqa: E402
from travel_triage.mapview import build_world_map, filter_alerts  # noqa: E402
from travel_triage.places import default_gazetteer  # noqa: E402
from travel_triage.reference import default_reference  # noqa: E402
from travel_triage.report import build_note, to_pdf, to_text  # noqa: E402
from travel_triage.rules import Level, assess  # noqa: E402
from travel_triage.tour import STEPS, tour_patient  # noqa: E402
from travel_triage.validation import form_problems  # noqa: E402


@pytest.fixture(scope="module")
def ref():
    return default_reference()


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


def tour_assessment(ref, gaz, stage="complete"):
    p = tour_patient(stage, TODAY)
    p.route = [gaz.locate(s) for s in p.route]
    return p, assess(p, [], ref, country_name=gaz.country_name)


# ---- guided demo ----------------------------------------------------------------


def test_tour_first_history_is_blocked_by_the_stopover_question(ref, gaz):
    p = tour_patient("first_history", TODAY)
    assert [s.place for s in p.route] == ["Lagos"]
    codes = [c for c, _ in form_problems(p, sex_chosen=True, prophylaxis_chosen=True)]
    assert codes == ["transits_asked"]


def test_tour_complete_history_passes_and_flags_falciparum_malaria(ref, gaz):
    p, a = tour_assessment(ref, gaz)
    assert [s.place for s in p.route] == ["Lagos", "Cairo"]
    assert form_problems(p, sex_chosen=True, prophylaxis_chosen=True) == []
    assert "malaria_pf" in {d.disease.id for d in a.by_level(Level.HIGH)}


def test_tour_walks_down_the_page():
    assert len(STEPS) == 7
    assert [s.anchor for s in STEPS] == [
        "tt-patient",
        "tt-travel",
        "tt-prevention",
        "tt-assess",
        "tt-results",
        "tt-map",
        "tt-note",
    ]
    assert not any(s.show_errors for s in STEPS)  # no step opens on an error
    assert [s.submitted for s in STEPS] == [False] * 4 + [True] * 3
    en = Translator("en")
    for n in range(1, len(STEPS) + 1):
        assert not en(f"tour.{n}.title").startswith("tour.")


# ---- clinical note -----------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "es"])
def test_note_text_has_the_essentials(ref, gaz, lang):
    p, a = tour_assessment(ref, gaz)
    t = Translator(lang)
    note = build_note(
        p,
        a,
        follow_ups(p, a, ref, country_name=gaz.country_name),
        t,
        ref,
        country_name=gaz.country_name,
        now=datetime(2026, 11, 24, 9, 0, tzinfo=UTC),
    )
    text = to_text(note)
    assert "Malaria (P. falciparum)" in text
    assert "Lagos" in text and "Cairo" in text
    assert "2026-11-24 09:00 UTC" in text
    assert t("export.footer") in text
    assert t("note.high", n=len(a.by_level(Level.HIGH))).upper() in text


def test_note_lists_dated_sources(ref, gaz):
    p = tour_patient("complete", TODAY)
    p.route = [gaz.locate(s) for s in p.route]
    reports = [alert("malaria_pf", "NG", published_days_ago=20, alert_id=7)]
    a = assess(p, reports, ref, country_name=gaz.country_name)
    text = to_text(build_note(p, a, [], Translator("en"), ref, country_name=gaz.country_name))
    assert f"published {ago(20)}" in text and "https://example.org" in text


def test_note_pdf_is_a_pdf_even_with_unusual_characters(ref, gaz):
    p, a = tour_assessment(ref, gaz)
    p.medical_history = "Type 2 diabetes – on metformin → stable ≥ 5 years, 東京"
    pdf = to_pdf(build_note(p, a, [], Translator("es"), ref, country_name=gaz.country_name))
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500


# ---- worldwide map -------------------------------------------------------------------


def test_filter_alerts_by_disease_publisher_status_and_date():
    a1 = alert("dengue", "BR", published_days_ago=10, alert_id=1)
    a2 = alert("cholera", "HT", published_days_ago=10, alert_id=2)
    a3 = alert("dengue", "TH", published_days_ago=400, alert_id=3)
    a4 = alert("dengue", "GB", published_days_ago=5, source="fcdo", alert_id=4)
    a4.alert_kind = "travel_advice"
    a2.status = "closed"
    everything = [a1, a2, a3, a4]
    assert filter_alerts(everything) == [a1, a2, a3]  # advice is never drawn
    assert filter_alerts(everything, diseases={"dengue"}) == [a1, a3]
    assert filter_alerts(everything, statuses={"unknown"}) == [a1, a3]
    assert filter_alerts(everything, since=ago(30)) == [a1, a2]
    assert filter_alerts(everything, authorities={"news"}) == []


def test_world_map_renders(ref):
    reports = [
        alert("dengue", "BR", alert_id=1),
        alert("mpox", "CD", precision="city", lat=-1.68, lon=29.22, city="Goma", alert_id=2),
    ]
    html = build_world_map(reports, ref, Translator("en"), today=TODAY).get_root().render()
    assert "Goma" in html


def test_country_filter_keeps_only_matching_locations_without_mutating_reports():
    report = alert("dengue", "BR", alert_id=1)
    report.places.extend(alert("dengue", "TH").places)
    other = alert("cholera", "HT", alert_id=2)
    filtered = filter_alerts([report, other], countries={"TH"}, diseases={"dengue"})

    assert [item.alert_id for item in filtered] == [1]
    assert [place.country_code for place in filtered[0].places] == ["TH"]
    assert [place.country_code for place in report.places] == ["BR", "TH"]
    assert filter_alerts([report, other], countries={"TH"}, diseases={"cholera"}) == []


def test_worldwide_region_publisher_and_date_filters_combine_on_the_same_location():
    picked = alert("dengue", "BR", precision="admin1", admin1="Central", source="ecdc", alert_id=1)
    picked.places.extend(alert("dengue", "TH", precision="admin1", admin1="Central").places)
    country_only = alert("dengue", "BR", admin1="Central", source="ecdc", alert_id=2)
    earlier = alert(
        "dengue", "BR", published_days_ago=11, precision="admin1", admin1="Central", source="ecdc", alert_id=3
    )
    other_source = alert("dengue", "BR", precision="admin1", admin1="Central", alert_id=4)
    reports = [picked, country_only, earlier, other_source]

    result = filter_alerts(
        reports,
        countries={"BR"},
        regions={("BR", "Central")},
        sources={"ecdc"},
        since=ago(10),
        until=ago(10),
    )
    assert [r.alert_id for r in result] == [1]
    assert [p.country_code for p in result[0].places] == ["BR"]
    assert len(picked.places) == 2
    assert filter_alerts(reports, countries={"TH"}, regions={("BR", "Central")}) == []
