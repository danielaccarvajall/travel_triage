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
    at.sidebar.button[0].click().run()
    assert not at.exception


def _cards(at, level="high"):
    return [m.value for m in at.markdown if f"tt-card {level}" in m.value]


def test_nothing_is_assessed_before_submit():
    at = _app()
    assert not at.exception
    _load_demo(at, "ebola_hcw")
    assert not _cards(at)                                   # filled in, but not yet assessed


def test_empty_form_lists_required_fields():
    at = _app()
    at.button(key="assess").click().run()
    assert not at.exception
    errors = [m.value for m in at.markdown if "<div class='tt-errors'>" in m.value]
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
    _load_demo(at, "nigeria_egypt")                        # Cairo transit: left the airport? not recorded
    at.button(key="assess").click().run()
    errors = [m.value for m in at.markdown if "<div class='tt-errors'>" in m.value]
    assert errors and "left the airport" in errors[0]
    assert not _cards(at)


def test_app_in_spanish():
    at = _app()
    at.sidebar.selectbox(key="lang").set_value("es").run()
    _load_demo(at, "dengue_delayed")
    at.button(key="assess").click().run()
    assert not at.exception
    assert any("ALTO" in c and "Dengue" in c for c in _cards(at))
