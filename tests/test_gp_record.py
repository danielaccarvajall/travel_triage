"""Synthetic GP records (HL7 FHIR R4) and the host / medication / laboratory rules."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest
from app_helpers import TODAY, patient, stop

from travel_triage.fhir import FHIR_DIR, Medication, load_record, parse_bundle
from travel_triage.host_rules import med_class
from travel_triage.reference import load_reference
from travel_triage.rules import assess


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def test_every_record_is_a_fhir_r4_bundle():
    files = sorted(FHIR_DIR.glob("*.json"))
    assert len(files) == 6  # the five brief scenarios + the showcase demo (ebola_hcw)
    allowed = {"Patient", "Condition", "MedicationStatement", "Immunization", "Observation"}
    for path in files:
        bundle = json.loads(path.read_text(encoding="utf-8"))
        assert bundle["resourceType"] == "Bundle" and bundle["type"] == "collection"
        kinds = {e["resource"]["resourceType"] for e in bundle["entry"]}
        assert "Patient" in kinds and kinds <= allowed, path.name
        assert all(e["fullUrl"].startswith("urn:uuid:") for e in bundle["entry"])


def test_dates_are_shifted_to_today():
    anchor = load_record("brief_4_strongyloides", today=date(2026, 11, 24))
    later = load_record("brief_4_strongyloides", today=date(2026, 12, 8))
    pred = [m for m in anchor.medications if "Prednisolone" in m.text][0]
    pred_later = [m for m in later.medications if "Prednisolone" in m.text][0]
    assert pred_later.start - pred.start == timedelta(days=14)
    assert anchor.travel[0].country_code == "BD"


def test_record_contents():
    rec = load_record("brief_4_strongyloides", today=TODAY)
    assert rec.sex == "female"
    assert rec.conditions[0].snomed == "195967001"  # asthma
    eos = rec.labs_by_loinc(["711-2"])
    assert [lab.value for lab in eos] == [0.7, 0.8]  # newest first


def test_missing_record_is_none():
    assert load_record("") is None
    assert load_record("no_such_patient") is None
    with pytest.raises(ValueError):
        parse_bundle({"resourceType": "Patient"})


def test_medication_classes(ref):
    cfg = ref.settings["host"]

    def med(text, route="oral"):
        return Medication("m", text, "", route, None, None, "active")

    assert med_class(med("Prednisolone 5 mg tablets"), cfg) == ["systemic_corticosteroid"]
    assert med_class(med("Beclometasone 200 micrograms inhaler", "inhaled"), cfg) == []
    assert med_class(med("Hydrocortisone cream", "topical"), cfg) == []
    assert med_class(med("Adalimumab 40 mg pen", "subcutaneous"), cfg) == ["biologic_or_immunosuppressant"]
    assert med_class(med("Ibuprofen 400 mg"), cfg) == ["nsaid_or_aspirin"]
    assert med_class(med("Atovaquone/proguanil (Malarone)"), cfg) == ["antimalarial"]


def test_strongyloides_rule_needs_both_steroid_and_exposure(ref):
    rec = load_record("brief_4_strongyloides", today=TODAY)
    p = patient([stop("FR", 30, 25)], symptoms=["abdominal_pain", "vomiting"], onset_days_ago=0, record=rec)
    # Bangladesh only in the GP record: still found, with "from the GP record" in the audit.
    a = assess(p, [], ref)
    alert = next(h for h in a.host_alerts if h.rule == "strongy_immunosuppression")
    assert any(line.params.get("source") == "record" for line in alert.audit if line.kind == "travel")
    no_steroid = replace(rec, medications=[m for m in rec.medications if "Prednisolone" not in m.text])
    p.record = no_steroid
    rules = [h.rule for h in assess(p, [], ref).host_alerts]
    assert "strongy_immunosuppression" not in rules
    assert "eosinophilia_tropical" in rules  # the eosinophilia is still worth a look


def test_antimalarial_in_record_silences_the_rule(ref):
    rec = load_record("brief_1_lagos_vfr", today=TODAY)
    p = patient([stop("NG", 31, 10, "Lagos")], symptoms=["fever"], onset_days_ago=3, record=rec)
    assert [h.rule for h in assess(p, [], ref).host_alerts] == ["no_antimalarial"]
    took = Medication(
        "m",
        "Atovaquone/proguanil 250/100 mg",
        "1 daily",
        "oral",
        TODAY - timedelta(33),
        TODAY - timedelta(3),
        "completed",
    )
    p.record = replace(rec, medications=[took])
    assert assess(p, [], ref).host_alerts == []


def test_no_record_no_host_alerts(ref):
    p = patient([stop("NG", 31, 10, "Lagos")], symptoms=["fever"], onset_days_ago=3)
    assert assess(p, [], ref).host_alerts == []


def test_scientific_names_are_italic():
    from travel_triage.sciname import italic_html, italic_md

    assert italic_html("Malaria (P. falciparum)") == "Malaria (<em>P. falciparum</em>)"
    assert italic_html("Strongyloides serology") == "<em>Strongyloides</em> serology"
    assert italic_html("Leishmania infantum") == "<em>Leishmania infantum</em>"
    assert italic_html("St. Louis encephalitis") == "St. Louis encephalitis"
    assert italic_md("P. vivax") == "_P. vivax_"
