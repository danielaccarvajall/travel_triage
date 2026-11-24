"""City-level refinement of endemic areas: Bogotá is not Buenaventura."""

from __future__ import annotations

import pytest
from app_helpers import patient

from travel_triage.places import default_gazetteer
from travel_triage.reference import default_reference
from travel_triage.rules import Level, assess


@pytest.fixture(scope="module")
def ref():
    return default_reference()


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


def _trip(gaz, place, country="CO"):
    from app_helpers import stop

    s = gaz.locate(stop(country, 20, 8, place=place))
    return patient([s], symptoms=("fever", "headache"), onset_days_ago=3)


def _malaria(ref, gaz, place, country="CO"):
    a = assess(_trip(gaz, place, country), [], ref, country_name=gaz.country_name)
    return next(d for d in a.diseases if d.disease.id == "malaria_pf")


def test_buenaventura_is_a_malaria_area(ref, gaz):
    d = _malaria(ref, gaz, "Buenaventura")
    assert d.level == Level.HIGH
    codes = [r.code for f in d.findings for r in f.reasons]
    assert "local_risk" in codes and "partial_cap" not in codes


def test_bogota_has_no_malaria_and_says_why(ref, gaz):
    d = _malaria(ref, gaz, "Bogotá")
    assert d.level == Level.NOT_FLAGGED
    reasons = [r for f in d.findings for r in f.reasons]
    assert [r.code for r in reasons] == ["local_no_risk"]
    assert "2,600 m" in reasons[0].params["reason"]


def test_bogota_is_too_high_for_dengue_too(ref, gaz):
    a = assess(_trip(gaz, "Bogota"), [], ref, country_name=gaz.country_name)
    dengue = next(d for d in a.diseases if d.disease.id == "dengue")
    assert dengue.level == Level.NOT_FLAGGED


def test_whole_country_stop_is_unchanged(ref, gaz):
    # No city given: the country-level rule still applies ("endemic in parts").
    d = _malaria(ref, gaz, "")
    codes = [r.code for f in d.findings for r in f.reasons]
    assert "link_endemic_partial" in codes and "local_no_risk" not in codes


def test_an_outbreak_report_still_counts_in_a_no_risk_city(ref, gaz):
    from app_helpers import alert

    report = alert("dengue", "CO", precision="city", lat=4.61, lon=-74.08, city="Bogotá")
    a = assess(_trip(gaz, "Bogotá"), [report], ref, country_name=gaz.country_name)
    dengue = next(d for d in a.diseases if d.disease.id == "dengue")
    assert dengue.level != Level.NOT_FLAGGED


def test_every_local_area_refines_an_endemic_country(ref):
    # An entry whose country is not endemic for any of its diseases would do nothing.
    for area in ref.local_areas:
        assert any(area.country in ref.endemic[d].countries for d in area.diseases if d in ref.endemic), (
            area.name
        )
