"""Smoke test: the Streamlit app runs, checks required fields, and shows results after "Assess risk"."""

from __future__ import annotations

from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def _app():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    return AppTest.from_file(str(APP), default_timeout=120).run()


def _load_demo(at, case_id):
    at.sidebar.selectbox(key="demo_choice").set_value(case_id).run()
    next(b for b in at.sidebar.button if b.label == "Load demo" or b.label == "Cargar demo").click().run()
    assert not at.exception


def _cards(at, level="high"):
    return [m.value for m in at.markdown if f"tt-card {level}" in m.value]


def test_nothing_is_assessed_before_submit():
    at = _app()
    assert not at.exception
    _load_demo(at, "ebola_hcw")
    assert not _cards(at)  # filled in, but not yet assessed


def test_empty_form_lists_required_fields():
    at = _app()
    at.button(key="assess").click().run()
    assert not at.exception
    errors = [m.value for m in at.markdown if "class='tt-errors'" in m.value]
    assert errors and "Age" in errors[0] and "Symptoms" in errors[0]
    assert not _cards(at)


def test_complete_demo_shows_results_after_submit():
    at = _app()
    _load_demo(at, "ebola_hcw")
    at.button(key="assess").click().run()
    assert not at.exception
    cards = _cards(at)
    assert any("Ebola" in c for c in cards)
    assert any("Malaria (P. falciparum)" in c for c in cards)


def test_incomplete_demo_asks_about_the_transit():
    at = _app()
    _load_demo(at, "nigeria_egypt")  # Cairo transit: left the airport? not recorded
    at.button(key="assess").click().run()
    errors = [m.value for m in at.markdown if "class='tt-errors'" in m.value]
    assert errors and "left the airport" in errors[0]
    assert not _cards(at)


def test_app_in_spanish():
    at = _app()
    at.sidebar.selectbox(key="lang").set_value("es").run()
    _load_demo(at, "dengue_delayed")
    at.button(key="assess").click().run()
    assert not at.exception
    assert any("ALTO" in c and "Dengue" in c for c in _cards(at))


def test_guided_demo_walks_through_the_story():
    at = _app()
    at.sidebar.button[0].click().run()  # "Start guided demo"
    assert not at.exception
    errors = [m.value for m in at.markdown if "class='tt-errors'" in m.value]
    assert errors and "stopovers" in errors[0]  # step 1: the missed stopover
    for _ in range(2):  # steps 2 and 3
        at.button(key="tour_next").click().run()
    assert not at.exception
    assert any("Malaria (P. falciparum)" in c for c in _cards(at))
    for _ in range(2):  # map, then the clinical note
        at.button(key="tour_next").click().run()
    assert not at.exception
    assert any("Malaria (P. falciparum)" in c.value for c in at.code)


def test_worldwide_map_view():
    at = _app()
    at.sidebar.radio(key="view").set_value("world").run()
    assert not at.exception
    assert any("tt-tiles four" in m.value for m in at.markdown)


def test_assess_does_not_rebuild_the_travel_table():
    """Regression: pressing "Assess risk" used to rebuild the travel table from what the
    server had received, so a cell edit the browser had not sent yet (a "No" for a
    transit, a date) disappeared and the required-field check kept failing."""
    at = _app()
    _load_demo(at, "nigeria_egypt")
    version = at.session_state.route_version
    at.button(key="assess").click().run()
    assert not at.exception
    assert at.session_state.route_version == version  # same table widget, edits kept
    at.button(key="assess").click().run()
    assert at.session_state.route_version == version


def test_travel_table_survives_a_switch_of_view():
    at = _app()
    _load_demo(at, "nigeria_egypt")
    at.sidebar.radio(key="view").set_value("world").run()
    at.sidebar.radio(key="view").set_value("assess").run()
    assert not at.exception
    places = list(at.session_state.route_df["place"])
    assert "Cairo" in places


def test_worldwide_table_is_compact():
    at = _app()
    at.sidebar.radio(key="view").set_value("world").run()
    tables = [d.value for d in at.dataframe]
    if not tables:
        pytest.skip("no reports in the database for the default filters")
    df = tables[-1]
    assert all(len(str(p)) < 60 for p in df.iloc[:, 2])  # one place, then "+N"
