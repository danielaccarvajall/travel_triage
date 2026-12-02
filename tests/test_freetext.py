"""The free-text reader (src/travel_triage/freetext.py): what it finds, what it
reads as absent, and how added findings reach the rules, the audit trail and
the clinical note. Nothing found changes a result until it is added."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from travel_triage import freetext
from travel_triage.fhir import GpRecord
from travel_triage.i18n import Translator, _load, available_languages
from travel_triage.patient import Patient, Stop
from travel_triage.reference import default_reference
from travel_triage.report import audit_text, build_note, free_text_label, to_text
from travel_triage.rules import assess

TODAY = date(2026, 12, 2)
REF = default_reference()
HOST = REF.settings["host"]


def read(text: str, sex: str = "female") -> dict[str, freetext.Finding]:
    return {f.key: f for f in freetext.extract(text, HOST, sex)}


def present(text: str, sex: str = "female") -> set[str]:
    return {k for k, f in read(text, sex).items() if not f.negated}


def absent(text: str) -> set[str]:
    return {k for k, f in read(text).items() if f.negated}


# --------------------------------------------------------------------------- reading


def test_symptoms_and_synonyms():
    found = present("Headache, aching muscles and joint pains. Bleeding gums when brushing teeth.")
    assert {"symptom:headache", "symptom:myalgia", "symptom:arthralgia", "symptom:bleeding"} <= found


@pytest.mark.parametrize(
    ("text", "negated", "kept"),
    [
        ("No rash.", {"symptom:rash"}, set()),
        ("Denies fever but has headache", {"symptom:fever"}, {"symptom:headache"}),
        (
            "No vomiting, diarrhoea or cough. Itchy rash.",
            {"symptom:vomiting", "symptom:diarrhoea", "symptom:cough"},
            {"symptom:rash"},
        ),
        ("Rash: none", {"symptom:rash"}, set()),
        ("Patient has not had any bleeding", {"symptom:bleeding"}, set()),
        ("No cough. Short of breath today.", {"symptom:cough"}, {"symptom:dyspnoea"}),
        ("Without neck stiffness, now confused", {"symptom:neck_stiffness"}, {"symptom:confusion"}),
        ("No vomiting, has rash", {"symptom:vomiting"}, {"symptom:rash"}),
        ("Denies cough, reports headache", {"symptom:cough"}, {"symptom:headache"}),
        ("He hasn't had any rash", {"symptom:rash"}, set()),
        ("She has had no fever", {"symptom:fever"}, set()),
    ],
)
def test_negation(text, negated, kept):
    assert absent(text) == negated
    assert present(text) == kept


def test_present_reading_wins_when_written_both_ways():
    assert "symptom:rash" in present("No rash on Monday. Rash today")


def test_disease_names_are_not_read_as_symptoms():
    assert present("Had dengue fever in 2019 and hay fever every spring") == set()


def test_longer_phrase_wins_over_the_shorter_inside_it():
    found = present("Vesicular rash on the hands")
    assert "symptom:vesicular_rash" in found and "symptom:rash" not in found


def test_temperature_above_38_reads_as_fever():
    assert "symptom:fever" in present("Temperature 39.4 C")
    assert "symptom:fever" not in present("Temperature 37.2 C")


def test_exposures():
    found = present("Swam in a lake, lots of mosquito bites, walked barefoot. Bitten by a dog in Bali.")
    assert {"exposure:freshwater", "exposure:mosquito", "exposure:soil", "exposure:animal_bite"} <= found


def test_medicines_with_class_and_route():
    found = read("On prednisolone 20 mg. Beclometasone steroid inhaler. Takes ibuprofen.")
    meds = {f.name: f for f in found.values() if f.kind == "medication"}
    assert meds["prednisolone"].value == "systemic_corticosteroid" and meds["prednisolone"].route == ""
    assert meds["steroid"].route == "inhaled"
    assert meds["ibuprofen"].value == "nsaid_or_aspirin"


def test_stopped_medicine_reads_as_absent():
    f = next(f for f in read("Stopped prednisolone last month").values() if f.kind == "medication")
    assert f.negated


def test_laboratory_values_and_words():
    found = read("Platelets 85 today. Hb 9.2. Eosinophilia. WBC: 2.1")
    labs = {f.value: f for f in found.values() if f.kind == "lab"}
    assert labs["platelets"].number == 85 and labs["platelets"].flag == "L"
    assert labs["haemoglobin"].number == 92  # g/dL read as g/L
    assert labs["eosinophils"].number is None and labs["eosinophils"].flag == "H"
    assert labs["wbc"].number == 2.1 and labs["wbc"].flag == "L"


def test_low_platelets_in_words_and_negated():
    assert read("Low platelets on bloods")["lab:platelets:L"].negated is False
    assert read("Platelets not low")["lab:platelets:L"].negated is True
    assert read("No thrombocytopenia")["lab:platelets:L"].negated is True


def test_pancytopenia_is_one_finding_and_three_low_results_for_the_rules():
    assert present("Pancytopenia.") == {"lab:pancytopenia:L"}
    p = Patient(sex="female", seen_on=TODAY, other_symptoms="Pancytopenia.")
    q = freetext.apply(p, freetext.extract_patient(p, HOST))
    rec = freetext.record_with_free_text(None, q, HOST)
    assert sorted(lab.name for lab in rec.labs) == ["haemoglobin", "platelets", "wbc"]
    assert all(lab.qualitative == "L" for lab in rec.labs)


def test_a_number_is_kept_over_the_word():
    found = present("Low platelets on Monday, platelets 85 today")
    assert "lab:platelets:85.0" in found and "lab:platelets:L" not in found


def test_vaccines_need_a_vaccination_word_or_a_brand():
    assert {"vaccine:yellow_fever", "vaccine:hav"} <= present(
        "Vaccinated against yellow fever and hepatitis A"
    )
    assert "vaccine:yellow_fever" in present("Stamaril 2019")
    assert not any(k.startswith("vaccine:") for k in present("Lives near a typhoid outbreak"))
    assert "vaccine:typhoid" in absent("Not vaccinated against typhoid")


def test_no_vaccines():
    assert "no_vaccines:none" in present("No vaccines before travel")
    assert "no_vaccines:none" in present("Unvaccinated")


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Took Malarone throughout", "prophylaxis:yes"),
        ("Did not take malaria tablets", "prophylaxis:no"),
        ("GP record: no antimalarial prescription", "prophylaxis:no"),
        ("12 weeks pregnant", "pregnancy:yes"),
        ("Not pregnant", "pregnancy:no"),
        ("Pregnancy test negative", "pregnancy:no"),
    ],
)
def test_prophylaxis_and_pregnancy(text, key):
    assert key in present(text)


# --------------------------------------------------------------------------- suggesting and adding


def patient(**kw) -> Patient:
    base = dict(
        age=30,
        sex="female",
        symptoms=["fever"],
        onset=TODAY - timedelta(days=3),
        route=[Stop("TH", "Bangkok", arrived=TODAY - timedelta(days=20), left=TODAY - timedelta(days=8))],
        transits_asked=True,
        vaccines_asked=True,
        malaria_prophylaxis="no",
        exposures_asked=True,
        seen_on=TODAY,
    )
    return Patient(**{**base, **kw})


def test_suggestions_skip_what_the_form_already_says_and_what_was_kept_as_text():
    p = patient(other_symptoms="Fever and rash, no cough", symptoms=["fever"])
    found = freetext.extract_patient(p, HOST)
    assert [f.key for f in freetext.suggestions(p, found)] == ["symptom:rash"]
    assert freetext.suggestions(p, found, dismissed={"symptom:rash"}) == []


def test_findings_change_nothing_until_added():
    p = patient(other_symptoms="Rash and joint pain. Platelets 60.", medical_history="Taking ibuprofen")
    before = assess(p, [], REF)
    assert not before.host_alerts
    assert p.symptoms == ["fever"]


def test_added_findings_reach_the_rules_and_are_marked():
    p = patient(other_symptoms="Rash and joint pain. Platelets 60.", medical_history="Taking ibuprofen")
    q = freetext.apply(p, freetext.suggestions(p, freetext.extract_patient(p, HOST)))
    assert {"rash", "arthralgia"} <= set(q.symptoms)
    a = assess(q, [], REF)
    rules = {h.rule for h in a.host_alerts}
    assert {"nsaid_dengue", "thrombocytopenia_travel"} <= rules  # no GP record needed
    t = Translator("en", reference=REF)
    lines = [audit_text(x, t) for h in a.host_alerts for x in h.audit if x.kind == "free_text"]
    assert any('"ibuprofen"' in line and "not in the GP record" in line for line in lines)
    assert any('"platelets 60" = 60 x10^9/L (low)' in line for line in lines)
    dengue = next(d for d in a.diseases if d.disease.id == "dengue")
    assert any(r.code == "symptoms_match" for r in dengue.reasons)
    note = to_text(build_note(q, a, [], t, REF))
    assert "From the free text" in note and 'Medicine: NSAID or aspirin ("ibuprofen")' in note


def test_low_platelets_in_words_fire_the_platelet_rule_with_the_limit_shown():
    p = patient(other_symptoms="Rash and joint pain. Low platelets.")
    q = freetext.apply(p, freetext.suggestions(p, freetext.extract_patient(p, HOST)))
    alert = next(h for h in assess(q, [], REF).host_alerts if h.rule == "thrombocytopenia_travel")
    assert alert.params["value"] == "<150"


def test_steroid_from_free_text_with_past_stay_in_bangladesh_warns_of_strongyloides():
    p = patient(
        symptoms=["fever", "abdominal_pain"],
        medical_history="Started prednisolone 40 mg two days ago. Lived in Bangladesh.",
        route=[Stop("BD", "Sylhet", arrived=TODAY - timedelta(days=1600), left=TODAY - timedelta(days=1460))],
    )
    q = freetext.apply(p, [f for f in freetext.extract_patient(p, HOST) if f.kind == "medication"])
    assert "strongy_immunosuppression" in {h.rule for h in assess(q, [], REF).host_alerts}


def test_inhaled_steroid_from_free_text_does_not_count_as_systemic():
    p = patient(
        medical_history="Beclometasone steroid inhaler",
        route=[Stop("BD", "Sylhet", arrived=TODAY - timedelta(days=1600), left=TODAY - timedelta(days=1460))],
    )
    q = freetext.apply(p, freetext.extract_patient(p, HOST))
    assert "strongy_immunosuppression" not in {h.rule for h in assess(q, [], REF).host_alerts}


def test_no_antimalarial_rule_needs_a_real_gp_record():
    p = patient(
        medical_history="Platelets 90",
        route=[Stop("NG", "Lagos", arrived=TODAY - timedelta(days=30), left=TODAY - timedelta(days=10))],
    )
    q = freetext.apply(p, freetext.extract_patient(p, HOST))
    assert "no_antimalarial" not in {h.rule for h in assess(q, [], REF).host_alerts}


def test_antimalarial_from_free_text_covers_the_trip_in_the_gp_record_check():
    rec = GpRecord("test-record", sex="female")
    lagos = [Stop("NG", "Lagos", arrived=TODAY - timedelta(days=30), left=TODAY - timedelta(days=10))]
    p = patient(route=lagos, exposures=["mosquito"], record=rec, medical_history="Took Malarone throughout")
    assert "no_antimalarial" in {h.rule for h in assess(p, [], REF).host_alerts}
    q = freetext.apply(p, freetext.extract_patient(p, HOST))
    assert q.malaria_prophylaxis == "yes"
    assert "no_antimalarial" not in {h.rule for h in assess(q, [], REF).host_alerts}


def test_negated_findings_are_never_applied():
    p = patient(other_symptoms="No rash")
    q = freetext.apply(p, freetext.extract_patient(p, HOST))
    assert "rash" not in q.symptoms and q.free_text == []


def test_pregnancy_is_not_suggested_for_a_male_patient():
    p = patient(sex="male", medical_history="Partner is pregnant")
    assert freetext.suggestions(p, freetext.extract_patient(p, HOST)) == []


# --------------------------------------------------------------------------- wording


@pytest.mark.parametrize("lang", sorted(available_languages()))
def test_every_finding_has_a_label_in_every_language(lang):
    t = Translator(lang, reference=REF)
    text = (
        "Rash, mosquito bites. Vaccinated against typhoid. No vaccines. Took Malarone. Not pregnant. "
        "On prednisolone and steroid inhaler. Platelets 85. Eosinophilia."
    )
    for f in freetext.extract(text, HOST, "female"):
        label = free_text_label(f, t, REF)
        assert "freetext." not in label and "gp.flag." not in label, (lang, label)
        assert label[0] == label[0].upper()


def test_label_no_longer_says_not_used_by_the_rules():
    for lang in available_languages():
        assert "not used" not in _load(lang)["patient.other_symptoms"]


def test_a_result_in_words_is_not_offered_when_the_gp_record_has_the_value():
    from travel_triage.demo import load_brief_scenarios, to_patient

    case = next(c for c in load_brief_scenarios() if c["id"] == "brief_3_leishmaniasis")
    p = to_patient(case)  # GP record with haemoglobin, white cells and platelets; text says "pancytopenia"
    assert freetext.suggestions(p, freetext.extract_patient(p, HOST)) == []
