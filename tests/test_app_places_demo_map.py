"""Local gazetteer, demo patients and map."""

from __future__ import annotations

import pytest
from app_helpers import TODAY, alert

from travel_triage.demo import load_demo_cases, to_patient
from travel_triage.i18n import Translator
from travel_triage.places import default_gazetteer
from travel_triage.reference import load_reference
from travel_triage.rules import Level, assess


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


@pytest.mark.parametrize(
    "country,typed,found",
    [
        ("NG", "Lagos", "Lagos"),
        ("ID", "Ubud, Bali", "Ubud"),
        ("ID", "Bali", "Bali"),
        ("SA", "Mecca", "Mecca Region"),
        ("ES", "malaga", "Málaga"),
        ("CD", "Goma", "Goma"),
    ],
)
def test_find_places(gaz, country, typed, found):
    assert gaz.find(country, typed).name == found


def test_unknown_place_falls_back_to_country_centre(gaz):
    from travel_triage.patient import Stop

    s = gaz.locate(Stop("NG", "Nowhereville"))
    assert not s.place_found and s.lat is not None


# Synthetic alerts so the demo expectations do not depend on today's database.
DEMO_ALERTS = [
    alert("ebola", "CD", precision="admin1", admin1="North Kivu", lat=-0.2, lon=29.3, alert_id=1),
    alert("zika", "ID", source="cdc_notices", alert_id=2),
    alert("mers", "SA", alert_id=3),
]
EXPECTED_HIGH = {
    "sierra_leone_malaria_lassa": "lassa",
    "dengue_delayed": "dengue",
    "nigeria_egypt": "malaria_pf",
    "ebola_hcw": "ebola",
    "lake_malawi": "schisto",
    "hajj": "mers",
}


@pytest.mark.parametrize("case", load_demo_cases(), ids=lambda c: c["id"])
def test_demo_cases(case, gaz):
    ref = load_reference()
    p = to_patient(case, TODAY)
    for s in p.route:
        gaz.locate(s)
        assert s.place_found, f"{case['id']}: {s.place} not in the gazetteer"
    result = assess(p, DEMO_ALERTS, ref, country_name=gaz.country_name)
    high = {d.disease.id for d in result.by_level(Level.HIGH)}
    if case["id"] == "not_travel":
        assert not high
    else:
        assert EXPECTED_HIGH[case["id"]] in high


def test_map_renders_route_and_alerts(gaz):
    pytest.importorskip("folium")
    from travel_triage.mapview import build_map

    ref = load_reference()
    case = next(c for c in load_demo_cases() if c["id"] == "ebola_hcw")
    p = to_patient(case, TODAY)
    for s in p.route:
        gaz.locate(s)
    result = assess(p, DEMO_ALERTS, ref, country_name=gaz.country_name)
    html = (
        build_map(p, result, DEMO_ALERTS, ref, Translator("en"), gaz.country_name, tiles=False)
        .get_root()
        .render()
    )
    assert "North Kivu" in html and "Goma" in html
    assert "openstreetmap" not in html.lower()  # offline mode makes no tile requests
