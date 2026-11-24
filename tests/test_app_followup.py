"""Follow-up prompts for information the clinician may have missed."""

from __future__ import annotations

import pytest
from app_helpers import alert, patient, stop

from travel_triage.followup import follow_ups
from travel_triage.patient import StopKind
from travel_triage.reference import load_reference
from travel_triage.rules import assess


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def prompts(p, ref, alerts=()):
    return {f.code: f for f in follow_ups(p, assess(p, list(alerts), ref), ref)}


def test_always_asks_about_stopovers_until_ticked(ref):
    p = patient([stop("NG", 30, 12)], transits_asked=False)
    got = prompts(p, ref)
    assert got["ask_transits"].priority == "urgent"
    p.transits_asked = True
    assert "ask_transits" not in prompts(p, ref)


def test_transit_asks_if_they_left_the_airport(ref):
    p = patient([stop("NG", 30, 12, place="Lagos"), stop("EG", 12, 12, place="Cairo", kind=StopKind.TRANSIT)])
    assert prompts(p, ref)["ask_left_airport"].params["stop"] == "Cairo"


def test_missing_dates_gaps_and_onset(ref):
    p = patient([stop("MW", 60, 40, place="Mangochi"), stop("TZ", 30, None, place="Zanzibar")],
                onset_days_ago=None)
    got = prompts(p, ref)
    assert got["ask_stop_dates"].params["stop"] == "Zanzibar"
    assert got["ask_gap"].params["a"] == "Mangochi"
    assert got["ask_onset"].priority == "urgent"


def test_prophylaxis_vaccines_and_exposures(ref):
    p = patient([stop("NG", 30, 12)], malaria_prophylaxis="unknown", vaccines_asked=False,
                exposures_asked=False)
    got = prompts(p, ref)
    assert "ask_prophylaxis" in got
    assert "ask_vaccines" in got
    assert "mosquito" in got["ask_exposures"].params["exposures"]


def test_pregnancy_asked_when_relevant(ref):
    p = patient([stop("ID", 20, 8)], symptoms=["fever", "rash", "conjunctivitis"])
    p.sex, p.age = "female", 30
    got = prompts(p, ref, [alert("zika", "ID")])
    assert "ask_pregnancy" in got
    p.pregnant = False
    assert "ask_pregnancy" not in prompts(p, ref, [alert("zika", "ID")])


def test_suggests_non_travel_causes_when_nothing_is_high(ref):
    p = patient([stop("ES", 130, 116)], symptoms=["cough"])
    assert "consider_non_travel" in prompts(p, ref)
