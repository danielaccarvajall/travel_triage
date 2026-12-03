"""Risk engine: each rule of src/travel_triage/rules.py, on synthetic data."""

from __future__ import annotations

import pytest
from app_helpers import ago, alert, patient, stop

from travel_triage.patient import StopKind
from travel_triage.reference import load_reference
from travel_triage.rules import Level, Timing, assess, check_timing, fill_missing_dates


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def level_of(result, disease_id):
    hit = [d for d in result.diseases if d.disease.id == disease_id]
    return hit[0].level if hit else None


def codes(result, disease_id):
    return {r.code for d in result.diseases if d.disease.id == disease_id for r in d.reasons}


# -- timing ---------------------------------------------------------------------


def test_timing_compatible_too_late_too_early(ref):
    dengue = ref.diseases["dengue"]  # 3-10 days
    s = stop("TH", arrived=20, left=8)
    assert check_timing(s, ago(3), dengue, 7)[0] == Timing.COMPATIBLE  # 5 days after leaving
    assert check_timing(s, ago(1), dengue, 0)[0] == Timing.COMPATIBLE  # 7 days
    late = stop("TH", arrived=60, left=40)
    assert check_timing(late, ago(3), dengue, 7)[0] == Timing.TOO_LATE  # 37 days > 10 + 7
    early = stop("TH", arrived=2, left=1)
    assert check_timing(early, ago(1), dengue, 7)[0] == Timing.TOO_EARLY  # 1 day < 3


def test_margin_extends_the_window(ref):
    dengue = ref.diseases["dengue"]
    s = stop("TH", arrived=30, left=15)  # onset 15 days after leaving
    assert check_timing(s, ago(0), dengue, 0)[0] == Timing.TOO_LATE
    assert check_timing(s, ago(0), dengue, 7)[0] == Timing.COMPATIBLE


def test_unknown_onset_or_dates(ref):
    d = ref.diseases["dengue"]
    assert check_timing(stop("TH", 10, 5), None, d, 7)[0] == Timing.UNKNOWN
    assert check_timing(stop("TH", None, None), ago(1), d, 7)[0] == Timing.UNKNOWN


def test_missing_dates_taken_from_neighbours():
    route = [stop("MW", 60, 40), stop("TZ", None, None), stop("KE", 20, 19)]
    filled = fill_missing_dates(route)
    assert filled[1].arrived == ago(40) and filled[1].left == ago(20)
    assert route[1].arrived is None  # the original is not modified


# -- links and classification ---------------------------------------------------------


def test_falciparum_fever_alone_is_high(ref):
    r = assess(patient([stop("NG", 30, 12)]), [], ref)
    assert level_of(r, "malaria_pf") == Level.HIGH
    assert "prophylaxis_no" in codes(r, "malaria_pf")


def test_endemic_with_fever_only_stays_in_view(ref):
    # Dengue endemic in Thailand, fever alone and no exposure: symptoms are a modifier,
    # not a filter, so it stays listed as a possible match (Tier 3) with the reason.
    r = assess(patient([stop("TH", 20, 8)]), [], ref)
    assert level_of(r, "dengue") == Level.LOW
    assert "unspecific_only" in codes(r, "dengue")


def test_route_specific_disease_needs_its_exposure(ref):
    # Schistosomiasis is caught only in fresh water: without it, set aside with the reason.
    r = assess(patient([stop("MW", 40, 20)]), [], ref)
    assert level_of(r, "schisto") == Level.NOT_FLAGGED
    assert "exposure_needed" in codes(r, "schisto")
    r = assess(patient([stop("MW", 40, 20)], exposures=["freshwater"]), [], ref)
    assert level_of(r, "schisto") != Level.NOT_FLAGGED


def test_no_matching_symptom_at_all_is_set_aside(ref):
    # Cholera in a patient with fever only: no recorded symptom is a feature of it.
    r = assess(patient([stop("NG", 20, 8)]), [], ref)
    assert level_of(r, "cholera") == Level.NOT_FLAGGED


def test_two_specific_symptoms_make_endemic_high(ref):
    r = assess(patient([stop("TH", 20, 8)], symptoms=["fever", "retro_orbital", "rash"]), [], ref)
    assert level_of(r, "dengue") == Level.HIGH


def test_outbreak_near_place_with_specific_symptom_is_high(ref):
    a = alert("chikungunya", "IT", precision="city", lat=44.5, lon=11.3)  # Bologna
    p = patient([stop("IT", 15, 6, place="Bologna", lat=44.49, lon=11.34)], symptoms=["fever", "arthralgia"])
    r = assess(p, [a], ref)
    assert level_of(r, "chikungunya") == Level.HIGH
    assert "link_outbreak" in codes(r, "chikungunya")


def test_outbreak_far_away_is_weaker(ref):
    a = alert("chikungunya", "IT", precision="city", lat=37.5, lon=15.1)  # Catania, ~1000 km
    p = patient([stop("IT", 15, 6, place="Milan", lat=45.46, lon=9.19)], symptoms=["fever", "arthralgia"])
    r = assess(p, [a], ref)
    assert "link_outbreak_far" in codes(r, "chikungunya")
    assert level_of(r, "chikungunya") == Level.LOW


def test_alert_outside_the_stay_period_is_ignored(ref):
    a = alert("chikungunya", "IT", published_days_ago=400)
    p = patient([stop("IT", 15, 6)], symptoms=["fever", "arthralgia"])
    assert level_of(assess(p, [a], ref), "chikungunya") is None


def test_fcdo_advice_alone_does_not_link(ref):
    a = alert("ebola", "GH", source="fcdo")
    p = patient([stop("GH", 15, 6)], exposures=["sick_contacts"])
    assert level_of(assess(p, [a], ref), "ebola") is None


def test_contact_diseases_need_an_exposure_for_high(ref):
    a = alert("ebola", "CD")
    no_contact = assess(patient([stop("CD", 15, 6)], symptoms=["fever", "diarrhoea"]), [a], ref)
    assert level_of(no_contact, "ebola") == Level.LOW
    assert "exposure_required" in codes(no_contact, "ebola")
    contact = assess(
        patient([stop("CD", 15, 6)], symptoms=["fever", "diarrhoea"], exposures=["healthcare"]), [a], ref
    )
    assert level_of(contact, "ebola") == Level.HIGH


def test_airport_transit_caps_at_low(ref):
    transit = stop("NG", 12, 12, kind=StopKind.TRANSIT, left_airport=False)
    r = assess(patient([transit]), [], ref)
    assert level_of(r, "malaria_pf") == Level.LOW
    assert "airside_transit" in codes(r, "malaria_pf")
    left = stop("NG", 12, 12, kind=StopKind.TRANSIT, left_airport=True)
    assert level_of(assess(patient([left]), [], ref), "malaria_pf") == Level.HIGH


def test_partly_endemic_country_needs_rural_stay(ref):
    r = assess(patient([stop("TH", 20, 8)]), [], ref)
    assert level_of(r, "malaria_pf") == Level.LOW
    assert "partial_cap" in codes(r, "malaria_pf")
    rural = assess(patient([stop("TH", 20, 8)], exposures=["rural"]), [], ref)
    assert level_of(rural, "malaria_pf") == Level.HIGH


def test_effective_vaccine_downgrades(ref):
    a = alert("yellow_fever", "CO")
    p = dict(route=[stop("CO", 15, 6)], symptoms=["fever", "jaundice"])
    assert level_of(assess(patient(**p), [a], ref), "yellow_fever") == Level.HIGH
    vaccinated = assess(patient(**p, vaccines=["yellow_fever"]), [a], ref)
    assert level_of(vaccinated, "yellow_fever") == Level.LOW
    assert "vaccinated_downgrade" in codes(vaccinated, "yellow_fever")


def test_timing_rules_out_old_travel(ref):
    r = assess(patient([stop("TH", 130, 116)], symptoms=["fever", "rash", "retro_orbital"]), [], ref)
    assert level_of(r, "dengue") == Level.NOT_FLAGGED
    assert not r.by_level(Level.HIGH)


def test_animal_bite_flags_rabies_without_symptoms(ref):
    r = assess(patient([stop("IN", 20, 8)], symptoms=[], exposures=["animal_bite"]), [], ref)
    assert level_of(r, "rabies") == Level.HIGH


def test_high_items_come_first(ref):
    r = assess(patient([stop("NG", 30, 12)], symptoms=["fever", "rash"]), [], ref)
    ranks = [d.level.rank for d in r.diseases]
    assert ranks == sorted(ranks)


def test_travel_advice_kind_never_links(ref):
    a = alert("ebola", "GH", source="who_don")
    a.alert_kind = "travel_advice"
    p = patient([stop("GH", 15, 6)], exposures=["sick_contacts"])
    assert level_of(assess(p, [a], ref), "ebola") is None


def test_source_end_date_limits_the_window(ref):
    a = alert("chikungunya", "IT", published_days_ago=100)  # default window would cover the stay
    p = patient([stop("IT", 15, 6)], symptoms=["fever", "arthralgia"])
    assert level_of(assess(p, [a], ref), "chikungunya") == Level.HIGH
    a.ends, a.status = ago(60), "closed"  # event ended before the trip
    assert level_of(assess(p, [a], ref), "chikungunya") is None


# -- diseases added 25 Nov 2026 -------------------------------------------------------


def test_safari_chancre_flags_east_african_sleeping_sickness(ref):
    p = patient([stop("ZM", 20, 10)], symptoms=["fever", "chancre"], exposures=["tsetse", "rural"])
    r = assess(p, [], ref)
    assert level_of(r, "hat_rhodesiense") == Level.HIGH
    assert "hat_rhodesiense" in ref.must_not_miss
    # Same trip without any insect or rural exposure: kept lower (exposure required).
    no_exposure = assess(patient([stop("ZM", 20, 10)], symptoms=["fever", "chancre"]), [], ref)
    assert level_of(no_exposure, "hat_rhodesiense") != Level.HIGH


def test_nipah_outbreak_needs_a_matching_exposure(ref):
    a = alert("nipah", "BD")
    p = dict(route=[stop("BD", 15, 6)], symptoms=["fever", "confusion"])
    assert level_of(assess(patient(**p), [a], ref), "nipah") == Level.LOW
    with_sap = assess(patient(**p, exposures=["raw_sap"]), [a], ref)
    assert level_of(with_sap, "nipah") == Level.HIGH


def test_new_diseases_have_exposures_and_symptoms(ref):
    new = [
        "hat_rhodesiense",
        "hat_gambiense",
        "vl",
        "rvf",
        "plague",
        "melioidosis",
        "brucellosis",
        "nipah",
        "diphtheria",
    ]
    for did in new:
        assert did in ref.diseases, did
        assert ref.compatible_symptoms(did) - set(ref.generic_symptoms), did
    for did in set(new) & ref.exposure_required:
        assert ref.exposures_for(did), did


# -- PAHO contextual surveillance evidence -----------------------------------


def test_paho_context_only_configuration(ref):
    assert "paho" in ref.settings["alerts"]["context_only_sources"]


def test_paho_alone_does_not_escalate_risk(ref):
    p = patient(
        [stop("IT", 15, 6)],
        symptoms=["fever", "arthralgia"],
    )

    a = alert("chikungunya", "IT", source="paho")
    a.alert_kind = "outbreak_report"
    a.source_authority = "official_agency"
    a.status = "unknown"

    baseline = assess(p, [], ref)
    contextual = assess(p, [a], ref)

    assert level_of(contextual, "chikungunya") == level_of(baseline, "chikungunya")

    assert "link_outbreak" not in codes(contextual, "chikungunya")

    assert "link_outbreak_far" not in codes(contextual, "chikungunya")


def test_paho_does_not_suppress_official_outbreak(ref):
    p = patient(
        [stop("IT", 15, 6)],
        symptoms=["fever", "arthralgia"],
    )

    who = alert("chikungunya", "IT", source="who_don")

    paho = alert("chikungunya", "IT", source="paho")
    paho.alert_id = who.alert_id + 1
    paho.alert_kind = "outbreak_report"
    paho.source_authority = "official_agency"
    paho.status = "unknown"

    official = assess(p, [who], ref)
    combined = assess(p, [who, paho], ref)

    assert level_of(official, "chikungunya") == Level.HIGH

    assert level_of(combined, "chikungunya") == level_of(official, "chikungunya")

    assert "link_outbreak" in codes(combined, "chikungunya")


def test_paho_does_not_suppress_endemic_risk(ref):
    p = patient(
        [stop("CO", 20, 8)],
        symptoms=["fever", "retro_orbital", "rash"],
    )

    a = alert("dengue", "CO", source="paho")
    a.alert_kind = "outbreak_report"
    a.source_authority = "official_agency"
    a.status = "unknown"

    baseline = assess(p, [], ref)
    contextual = assess(p, [a], ref)

    assert level_of(baseline, "dengue") == Level.HIGH

    assert level_of(contextual, "dengue") == Level.HIGH

    assert "link_outbreak" not in codes(contextual, "dengue")
