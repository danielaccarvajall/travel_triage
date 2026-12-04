"""The showcase demo patient (ebola_hcw): one case that shows the main features together.

A nurse who worked in Goma (DR Congo), then visited bat caves in Musanze (Rwanda),
and flew home through Addis Ababa without leaving the airport. With no outbreak
reports at all (so the result does not change as the alert database refreshes) it
must still show: several places on the route map, a falciparum card in Tier 1 with
the artemisinin resistance note for Rwanda, "isolate now" from the viral
haemorrhagic fever screen, and GP record checks with their audit lines.
"""

from __future__ import annotations

import pytest
from app_helpers import TODAY

from travel_triage.demo import load_demo_cases, to_patient
from travel_triage.followup import follow_ups
from travel_triage.places import default_gazetteer
from travel_triage.reference import load_reference
from travel_triage.rules import Level, assess

CASE = next(c for c in load_demo_cases() if c["id"] == "ebola_hcw")


@pytest.fixture(scope="module")
def result():
    ref = load_reference()
    gaz = default_gazetteer()
    p = to_patient(CASE, today=TODAY)
    for s in p.route:
        gaz.locate(s)
    return p, assess(p, [], ref, country_name=gaz.country_name), ref


def test_route_has_two_stays_and_an_airside_stopover(result):
    p, _, _ = result
    assert [s.country_code for s in p.route] == ["CD", "RW", "ET"]
    assert all(s.place_found for s in p.route)
    stopover = p.route[-1]
    assert stopover.kind.value == "transit" and stopover.left_airport is False


def test_falciparum_is_tier_1_with_the_rwanda_resistance_note(result):
    _, a, _ = result
    pf = next(d for d in a.diseases if d.disease.id == "malaria_pf")
    assert pf.level == Level.HIGH and pf.tier == 1 and pf.act_today
    notes = {r.note.id for r in pf.resistance}
    assert "pf_artemisinin_africa" in notes
    # The note comes from the stay in Rwanda, not from the airside stop in Ethiopia.
    assert "pf_hrp2_deletion_horn" not in notes


def test_bat_caves_in_a_filovirus_country_mean_isolate_now(result):
    p, a, ref = result
    assert a.hcid_screen is not None
    assert a.hcid_screen.isolate_now and "bats_caves" in a.hcid_screen.met
    assert follow_ups(p, a, ref)[0].code == "hcid_isolate"


def test_gp_record_checks_fire_with_audit_lines(result):
    p, a, _ = result
    assert p.record is not None
    rules = {h.rule: h for h in a.host_alerts}
    assert {"thrombocytopenia_travel", "nsaid_dengue"} <= set(rules)
    for h in rules.values():
        assert h.tier == 1
        assert {line.kind for line in h.audit} == {"record", "travel", "rule"}
    # Prophylaxis is in the record, so the "no antimalarial" check must not fire,
    # yet falciparum stays in Tier 1 (prophylaxis lowers the risk, it does not exclude it).
    assert "no_antimalarial" not in rules
