"""The hackathon brief's four clinical scenarios and its negative control.

Each case lives in config/brief_scenarios.json with what the brief expects the
system to show. These tests run the real engine on them, with no outbreak
reports (so the result does not change as the alert database refreshes): only
the endemic reference, incubation periods and rules. A separate test adds a
multi-country summary to show it no longer creates alerts in low-risk places.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from app_helpers import TODAY

from travel_triage.alerts import AlertPlace, OutbreakAlert
from travel_triage.demo import load_brief_scenarios, to_patient
from travel_triage.followup import follow_ups
from travel_triage.reference import load_reference
from travel_triage.rules import Level, assess

CASES = {c["id"]: c for c in load_brief_scenarios()}


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def run(ref, case_id, alerts=()):
    p = to_patient(CASES[case_id], today=TODAY)
    a = assess(p, list(alerts), ref)
    return p, a, {d.disease.id: d for d in a.diseases}


def test_all_five_cases_are_defined():
    assert len(CASES) == 5
    assert all("expected" in c for c in CASES.values())


@pytest.mark.parametrize("case_id", list(CASES))
def test_expected_diseases_are_flagged(ref, case_id):
    exp = CASES[case_id]["expected"]
    _, _, by_id = run(ref, case_id)
    for did in exp.get("flagged", []):
        assert did in by_id and by_id[did].level != Level.NOT_FLAGGED, did
    for did in exp.get("potential_exposure", []):
        assert by_id[did].category == "potential_exposure", did
    for did in exp.get("act_today", []):
        assert by_id[did].act_today, did
    for did, notes in exp.get("safety", {}).items():
        assert set(notes) <= set(by_id[did].safety), did


def test_scenario_1_lassa_screen_even_out_of_season(ref):
    p, a, by_id = run(ref, "brief_1_lagos_vfr")
    # The Lassa card itself may be set aside (only non-specific symptoms, outside
    # the December-April peak), but the screen must still be asked.
    assert by_id["lassa"].level == Level.NOT_FLAGGED
    assert a.hcid_screen is not None
    assert "Lassa fever" in a.hcid_screen.diseases
    assert "Lassa fever" in a.hcid_screen.off_season
    fus = follow_ups(p, a, ref)
    assert fus[0].code == "hcid_screen_off_season" and fus[0].priority == "urgent"


def test_scenario_1_screen_wording_in_season(ref):
    p = to_patient(CASES["brief_1_lagos_vfr"], today=TODAY.replace(month=2, day=20))  # Lassa peak season
    a = assess(p, [], ref)
    assert a.hcid_screen is not None and not a.hcid_screen.off_season
    assert follow_ups(p, a, ref)[0].code == "hcid_screen"


def test_scenario_1_no_screen_without_fever_or_after_21_days(ref):
    case = CASES["brief_1_lagos_vfr"]
    p = to_patient(case, today=TODAY)
    p.symptoms = ["headache", "myalgia"]
    assert assess(p, [], ref).hcid_screen is None
    p = to_patient(case, today=TODAY)
    p.route[0].arrived = p.onset - timedelta(days=40)
    p.route[0].left = p.onset - timedelta(days=22)  # left more than 21 days before onset
    assert assess(p, [], ref).hcid_screen is None


def test_scenario_2_dengue_warns_against_nsaids(ref):
    _, _, by_id = run(ref, "brief_2_thailand_dengue")
    assert "avoid_nsaids" in by_id["dengue"].safety
    assert "rule_out_malaria" in by_id["dengue"].safety
    assert by_id["malaria_pf"].level != Level.NOT_FLAGGED  # malaria stays on the list


def test_rule_out_malaria_only_with_a_malaria_link(ref):
    p = to_patient(CASES["brief_2_thailand_dengue"], today=TODAY)
    p.route[0].country_code = "SG"  # dengue, no malaria
    by_id = {d.disease.id: d for d in assess(p, [], ref).diseases}
    assert "avoid_nsaids" in by_id["dengue"].safety
    assert "rule_out_malaria" not in by_id["dengue"].safety


def test_scenario_3_long_latency_beyond_21_days(ref):
    p, _, by_id = run(ref, "brief_3_leishmaniasis")
    days = (p.onset - p.route[-1].left).days
    assert days > 200  # far outside a "last 21 days" screen
    assert by_id["vl"].category == "potential_exposure"


def test_scenario_4_strongyloides_flagged_years_later(ref):
    _, _, by_id = run(ref, "brief_4_strongyloides")
    assert by_id["strongy"].level != Level.NOT_FLAGGED


def test_scenario_4_steroid_trigger_is_an_immediate_safety_alert(ref):
    _, a, by_id = run(ref, "brief_4_strongyloides")
    assert by_id["strongy"].act_today
    alert = next(h for h in a.host_alerts if h.rule == "strongy_immunosuppression")
    assert alert.priority == "immediate"
    kinds = {line.kind for line in alert.audit}
    assert kinds == {"record", "travel", "rule"}  # record field + travel delta + rule
    assert any(line.code == "record_lab" for line in alert.audit)  # historical eosinophilia


def test_scenario_1_no_antimalarial_in_gp_record(ref):
    _, a, by_id = run(ref, "brief_1_lagos_vfr")
    assert [h.rule for h in a.host_alerts] == ["no_antimalarial"]
    assert "no_antimalarial" in by_id["malaria_pf"].escalated_by


def test_scenario_2_ibuprofen_and_low_platelets(ref):
    _, a, by_id = run(ref, "brief_2_thailand_dengue")
    rules = {h.rule for h in a.host_alerts}
    assert {"nsaid_dengue", "thrombocytopenia_travel"} <= rules
    assert by_id["dengue"].act_today
    # Thailand is only partly malarious: no "no antimalarial" escalation, but films are still asked.
    assert "no_antimalarial" not in rules
    assert "rule_out_malaria" in by_id["dengue"].safety


def test_scenario_3_pancytopenia_keeps_leishmaniasis_in_view(ref):
    _, a, by_id = run(ref, "brief_3_leishmaniasis")
    alert = next(h for h in a.host_alerts if h.rule == "pancytopenia_vl")
    assert alert.priority == "consider"
    assert not by_id["vl"].act_today


def test_control_stays_quiet(ref):
    p, a, _ = run(ref, "brief_5_control")
    assert p.record is not None
    assert a.host_alerts == []
    assert [d.disease.id for d in a.diseases if d.level != Level.NOT_FLAGGED] == []
    assert a.hcid_screen is None
    assert not any(d.safety for d in a.diseases if d.level != Level.NOT_FLAGGED)


def _multi_country(disease_id: str, countries: list[str], title: str) -> OutbreakAlert:
    return OutbreakAlert(
        alert_id=99,
        source="ecdc",
        source_type="official",
        confidence="high",
        disease_id=disease_id,
        disease_name=disease_id,
        severity=None,
        title=title,
        url="https://example.org",
        published=TODAY,
        places=[
            AlertPlace(c, c, None, None, None, None, "country", "ner", "found_in_text") for c in countries
        ],
    )


def test_control_ignores_countries_only_named_in_a_multi_country_summary(ref):
    # ECDC "Ebola disease: Multi-country outbreak" names France for one imported case.
    ebola = _multi_country(
        "ebola", ["CD", "UG", "KE", "NG", "DE", "NL", "FR"], "Ebola disease: Multi-country outbreak"
    )
    measles = _multi_country(
        "measles", ["RO", "IT", "BG", "PT", "FR"], "Measles - Multi-country - Monitoring"
    )
    _, a, by_id = run(ref, "brief_5_control", [ebola, measles])
    assert [d.disease.id for d in a.diseases if d.level != Level.NOT_FLAGGED] == []
    assert any(r.code == "summary_mention" for f in by_id["ebola"].findings for r in f.reasons)


def test_summary_still_counts_where_the_source_states_the_place(ref):
    ebola = _multi_country("ebola", ["CD", "UG", "KE", "NG", "FR"], "Ebola disease: Multi-country outbreak")
    stated = AlertPlace("FR", "FR", None, None, None, None, "country", "source_field", "stated_by_source")
    ebola.places.append(stated)
    _, _, by_id = run(ref, "brief_5_control", [ebola])
    assert any(f.link == "outbreak" for f in by_id["ebola"].findings)


# The brief's tiers: what each scenario must put in Tier 1 (immediate action) and
# Tier 2 (consider in the differential); the control has nothing in either.
TIERS = {
    "brief_1_lagos_vfr": {"malaria_pf": 1},
    "brief_2_thailand_dengue": {"dengue": 1},
    "brief_3_leishmaniasis": {"vl": 2},
    "brief_4_strongyloides": {"strongy": 1},
}


@pytest.mark.parametrize("case_id", list(TIERS))
def test_scenarios_land_in_the_brief_tier(ref, case_id):
    _, _, by_id = run(ref, case_id)
    for did, tier in TIERS[case_id].items():
        assert by_id[did].tier == tier, (did, by_id[did].tier)


def test_control_has_nothing_in_tier_1_or_2(ref):
    _, a, _ = run(ref, "brief_5_control")
    assert not [d.disease.id for d in a.diseases if d.tier in (1, 2)]
    assert not [h.rule for h in a.host_alerts if h.tier in (1, 2)]


def test_tier_follows_the_category():
    # Not flagged has no tier; a possible match alone is Tier 3 (collapsed).
    _, a, _ = run(load_reference(), "brief_3_leishmaniasis")
    for d in a.diseases:
        if d.level == Level.NOT_FLAGGED:
            assert d.tier is None
        elif d.level == Level.LOW:
            assert d.tier == 3
        elif d.act_today:
            assert d.tier == 1
