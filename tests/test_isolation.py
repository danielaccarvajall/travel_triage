"""Isolation is a separate question from "act today", and the viral haemorrhagic
fever (VHF) screen follows the PHE criteria used in UK hospital guidance.

Falciparum malaria can kill within days but does not spread from person to person
in the UK; Lassa fever can. A positive test for one must not hide the other.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from app_helpers import TODAY, alert

from travel_triage.demo import load_demo_cases, to_patient
from travel_triage.followup import follow_ups
from travel_triage.i18n import Translator
from travel_triage.patient import Patient, Stop
from travel_triage.reference import load_reference
from travel_triage.rules import Level, assess


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def kenema(exposures, symptoms=("fever", "headache", "sore_throat")):
    """Fever 7 days after leaving Kenema, in November (outside the Lassa peak season)."""
    return Patient(
        symptoms=list(symptoms),
        onset=TODAY - timedelta(days=2),
        route=[Stop("SL", "Kenema", arrived=TODAY - timedelta(days=23), left=TODAY - timedelta(days=9))],
        exposures=list(exposures),
        exposures_asked=True,
        transits_asked=True,
    )


def by_id(a):
    return {d.disease.id: d for d in a.diseases}


def test_isolation_and_contact_lists(ref):
    assert {"lassa", "ebola", "marburg", "cchf", "mers", "measles"} <= ref.isolate
    assert "malaria_pf" not in ref.isolate and "lepto" not in ref.isolate
    assert {"malaria_pf", "lepto", "lassa"} <= ref.call_id_now
    assert "lepto" in ref.must_not_miss


def test_sierra_leone_demo_keeps_malaria_and_isolates_for_lassa(ref):
    case = next(c for c in load_demo_cases() if c["id"] == "sierra_leone_malaria_lassa")
    p = to_patient(case, TODAY)
    a = assess(p, [], ref)
    d = by_id(a)
    # Both in Tier 1: one confirmed infection does not end the search.
    assert d["malaria_pf"].tier == 1 and d["lassa"].tier == 1
    assert d["lassa"].isolate and not d["malaria_pf"].isolate
    assert d["malaria_pf"].call_id_now
    # Rural stay in a Lassa area meets a PHE criterion: isolate now, not "ask".
    assert a.hcid_screen.isolate_now and a.hcid_screen.met == ["rural"]
    assert follow_ups(p, a, ref)[0].code == "hcid_isolate"


def test_out_of_season_lassa_without_criteria_still_asks(ref):
    p = kenema(["sick_contacts"], symptoms=("fever",))
    a = assess(p, [], ref)
    assert a.hcid_screen is not None and not a.hcid_screen.isolate_now
    assert by_id(a)["lassa"].tier == 3  # possible match, kept in view
    assert follow_ups(p, a, ref)[0].code.startswith("hcid_screen")


def test_current_outbreak_meets_the_criteria(ref):
    lassa = alert("lassa", "SL", published_days_ago=20)
    a = assess(kenema(["sick_contacts"]), [lassa], ref)
    assert a.hcid_screen.met == ["outbreak"] and a.hcid_screen.met_diseases == ["lassa"]
    d = by_id(a)
    assert d["lassa"].tier == 1 and d["malaria_pf"].tier == 1


def test_criterion_lifts_a_set_aside_card(ref):
    # Fever alone, out of season: the Lassa card would be set aside; a rural stay in a
    # Lassa area meets a criterion, so the card comes back as Tier 1 with the reason.
    a = assess(kenema(["rural"], symptoms=("fever",)), [], ref)
    lassa = by_id(a)["lassa"]
    assert lassa.level != Level.NOT_FLAGGED and lassa.tier == 1
    assert any(r.code == "vhf_criteria" for r in lassa.modifiers)


def test_filovirus_area_triggers_the_screen(ref):
    p = Patient(
        symptoms=["fever"],
        onset=TODAY - timedelta(days=2),
        route=[Stop("UG", "Kampala", arrived=TODAY - timedelta(days=20), left=TODAY - timedelta(days=5))],
        exposures=["bats_caves"],
        exposures_asked=True,
    )
    hs = assess(p, [], ref).hcid_screen
    assert hs is not None and "bats_caves" in hs.met


@pytest.mark.parametrize("lang", ["en", "es", "fr", "de", "it", "pl", "zh", "ar", "hi"])
def test_criteria_are_written_in_words(ref, lang):
    case = next(c for c in load_demo_cases() if c["id"] == "sierra_leone_malaria_lassa")
    p = to_patient(case, TODAY)
    a = assess(p, [], ref)
    t = Translator(lang)
    text = t.followup(follow_ups(p, a, ref)[0])
    assert "{" not in text and "vhf.criterion" not in text
    assert t("vhf.criterion.rural") in text
