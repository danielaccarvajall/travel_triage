"""Smoke test: the Streamlit app runs, loads a demo and shows a HIGH item."""

from __future__ import annotations

from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_app_runs_with_a_demo_patient():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception
    at.sidebar.selectbox(key="demo_choice").set_value("nigeria_egypt").run()
    at.sidebar.button[0].click().run()
    assert not at.exception
    cards = [m.value for m in at.markdown if "tt-card high" in m.value]
    assert any("Malaria (P. falciparum)" in c for c in cards)
    assert any("Cairo" in m.value for m in at.markdown)          # the stopover follow-up question


def test_app_in_spanish():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=120).run()
    at.sidebar.selectbox(key="lang").set_value("es").run()
    at.sidebar.selectbox(key="demo_choice").set_value("dengue_delayed").run()
    at.sidebar.button[0].click().run()
    assert not at.exception
    cards = [m.value for m in at.markdown if "tt-card high" in m.value]
    assert any("ALTO" in c and "Dengue" in c for c in cards)
