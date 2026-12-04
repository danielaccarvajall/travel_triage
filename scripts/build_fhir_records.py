"""Write the synthetic GP records (HL7 FHIR R4 JSON) for the brief's scenarios.

The records are SYNTHETIC: no real patient. Each file is a FHIR `Bundle` of type
`collection` with the resources a GP Summary Care Record / GP Connect query
returns: Patient, Condition, MedicationStatement, Immunization and Observation
(laboratory results, and travel/residence history recorded by the GP).

Dates are written relative to an anchor date (``ANCHOR``) recorded in each
bundle's `meta.tag`; the app shifts them to "today" when it loads a record, so
the demos stay current. Run again after editing: python scripts/build_fhir_records.py
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

ANCHOR = date(2026, 11, 24)
OUT = Path(__file__).resolve().parents[1] / "data" / "fhir"

SNOMED = "http://snomed.info/sct"
LOINC = "http://loinc.org"
UCUM = "http://unitsofmeasure.org"
ISO_COUNTRY = "urn:iso:std:iso:3166"
ANCHOR_TAG = {
    "system": "https://github.com/danielaccarvajall/travel_triage/synthetic-anchor",
    "code": ANCHOR.isoformat(),
}

# LOINC codes for the full blood count values used by the rules.
LABS = {
    "eosinophils": ("711-2", "Eosinophils [#/volume] in Blood by Automated count", "10*9/L", (0.0, 0.5)),
    "platelets": ("777-3", "Platelets [#/volume] in Blood by Automated count", "10*9/L", (150, 400)),
    "haemoglobin": ("718-7", "Hemoglobin [Mass/volume] in Blood", "g/L", (130, 170)),
    "haemoglobin_f": ("718-7", "Hemoglobin [Mass/volume] in Blood", "g/L", (120, 150)),
    "wbc": ("6690-2", "Leukocytes [#/volume] in Blood by Automated count", "10*9/L", (4.0, 11.0)),
    "neutrophils": ("751-8", "Neutrophils [#/volume] in Blood by Automated count", "10*9/L", (2.0, 7.5)),
}


def day(days_ago: int) -> str:
    return (ANCHOR - timedelta(days=days_ago)).isoformat()


def patient(pid: str, age: int, sex: str) -> dict:
    return {
        "resourceType": "Patient",
        "id": pid,
        "meta": {"tag": [ANCHOR_TAG]},
        "identifier": [{"system": "urn:travel-triage:synthetic-id", "value": pid}],
        "name": [{"text": "Synthetic patient (no real person)"}],
        "gender": sex,
        "birthDate": f"{ANCHOR.year - age}-01-01",
    }


def condition(pid: str, n: int, text: str, onset_days_ago: int, snomed: str | None = None) -> dict:
    code = {"text": text}
    if snomed:
        code["coding"] = [{"system": SNOMED, "code": snomed, "display": text}]
    return {
        "resourceType": "Condition",
        "id": f"{pid}-cond-{n}",
        "clinicalStatus": {
            "coding": [
                {"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}
            ]
        },
        "code": code,
        "subject": {"reference": f"Patient/{pid}"},
        "onsetDateTime": day(onset_days_ago),
    }


def medication(
    pid: str,
    n: int,
    text: str,
    dose: str,
    route: str,
    start_days_ago: int,
    status: str = "active",
    source: str = "GP prescription",
) -> dict:
    return {
        "resourceType": "MedicationStatement",
        "id": f"{pid}-med-{n}",
        "status": status,
        "medicationCodeableConcept": {"text": text},
        "subject": {"reference": f"Patient/{pid}"},
        "effectivePeriod": {"start": day(start_days_ago)},
        "informationSource": {"display": source},
        "dosage": [{"text": dose, "route": {"text": route}}],
    }


def immunization(pid: str, n: int, text: str, days_ago: int) -> dict:
    return {
        "resourceType": "Immunization",
        "id": f"{pid}-imm-{n}",
        "status": "completed",
        "vaccineCode": {"text": text},
        "patient": {"reference": f"Patient/{pid}"},
        "occurrenceDateTime": day(days_ago),
    }


def lab(pid: str, n: int, kind: str, value: float, days_ago: int) -> dict:
    loinc, display, unit, (lo, hi) = LABS[kind]
    flag = "L" if value < lo else "H" if value > hi else "N"
    return {
        "resourceType": "Observation",
        "id": f"{pid}-lab-{n}",
        "status": "final",
        "category": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                        "code": "laboratory",
                    }
                ]
            }
        ],
        "code": {"coding": [{"system": LOINC, "code": loinc, "display": display}], "text": display},
        "subject": {"reference": f"Patient/{pid}"},
        "effectiveDateTime": day(days_ago),
        "valueQuantity": {"value": value, "unit": unit, "system": UCUM, "code": unit},
        "referenceRange": [{"low": {"value": lo, "unit": unit}, "high": {"value": hi, "unit": unit}}],
        "interpretation": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
                        "code": flag,
                    }
                ]
            }
        ],
    }


def travel(
    pid: str, n: int, country: str, name: str, arrived_days_ago: int, left_days_ago: int, note: str
) -> dict:
    """Travel or residence abroad as the GP recorded it (social history Observation)."""
    return {
        "resourceType": "Observation",
        "id": f"{pid}-travel-{n}",
        "status": "final",
        "category": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                        "code": "social-history",
                    }
                ]
            }
        ],
        "code": {"text": "Travel or residence abroad"},
        "subject": {"reference": f"Patient/{pid}"},
        "effectivePeriod": {"start": day(arrived_days_ago), "end": day(left_days_ago)},
        "valueCodeableConcept": {
            "coding": [{"system": ISO_COUNTRY, "code": country, "display": name}],
            "text": name,
        },
        "note": [{"text": note}],
    }


def bundle(pid: str, resources: list[dict]) -> dict:
    return {
        "resourceType": "Bundle",
        "id": f"{pid}-gp-record",
        "meta": {"tag": [ANCHOR_TAG]},
        "type": "collection",
        "entry": [{"fullUrl": f"urn:uuid:{r['id']}", "resource": r} for r in resources],
    }


RECORDS = {
    "brief_1_lagos_vfr": lambda p: [
        patient(p, 34, "male"),
        immunization(p, 1, "Yellow fever (certificate, 2015)", 4000),
    ],
    "brief_2_thailand_dengue": lambda p: [
        patient(p, 26, "female"),
        medication(
            p,
            1,
            "Ibuprofen 400 mg tablets",
            "400 mg three times a day",
            "oral",
            2,
            source="Patient report (over the counter)",
        ),
        lab(p, 1, "platelets", 85, 0),
        lab(p, 2, "wbc", 3.1, 0),
        lab(p, 3, "haemoglobin_f", 138, 0),
    ],
    "brief_3_leishmaniasis": lambda p: [
        patient(p, 52, "male"),
        condition(p, 1, "Suspected lymphoma: referred to haematology (two-week-wait)", 10),
        lab(p, 1, "haemoglobin", 98, 7),
        lab(p, 2, "wbc", 2.6, 7),
        lab(p, 3, "neutrophils", 1.1, 7),
        lab(p, 4, "platelets", 92, 7),
    ],
    "brief_4_strongyloides": lambda p: [
        patient(p, 61, "female"),
        condition(p, 1, "Asthma", 9000, snomed="195967001"),
        medication(
            p,
            1,
            "Prednisolone 5 mg tablets",
            "40 mg once daily",
            "oral",
            2,
            source="Hospital admission (acute asthma)",
        ),
        medication(p, 2, "Beclometasone 200 micrograms inhaler", "2 puffs twice daily", "inhaled", 2000),
        medication(p, 3, "Salbutamol 100 micrograms inhaler", "2 puffs when required", "inhaled", 5000),
        lab(p, 1, "eosinophils", 0.8, 1100),
        lab(p, 2, "eosinophils", 0.7, 400),
        travel(p, 1, "BD", "Bangladesh", 1825, 1460, "Lived with family in a rural village for a year."),
    ],
    # The showcase demo (config/demo_cases.json): antimalarial prophylaxis was taken (it
    # lowers the risk but does not rule malaria out), an over-the-counter NSAID, and
    # out-of-hours bloods yesterday with low platelets and white cells.
    "ebola_hcw": lambda p: [
        patient(p, 29, "female"),
        immunization(p, 1, "Yellow fever (certificate, 2019)", 2600),
        immunization(p, 2, "Hepatitis A", 60),
        medication(
            p,
            1,
            "Atovaquone 250 mg / proguanil 100 mg tablets",
            "1 tablet daily, from 2 days before travel until 7 days after leaving",
            "oral",
            42,
            status="completed",
            source="GP prescription (travel)",
        ),
        medication(
            p,
            2,
            "Ibuprofen 400 mg tablets",
            "400 mg three times a day",
            "oral",
            1,
            source="Patient report (over the counter)",
        ),
        lab(p, 1, "platelets", 88, 1),
        lab(p, 2, "wbc", 2.9, 1),
        lab(p, 3, "haemoglobin_f", 128, 1),
    ],
    "brief_5_control": lambda p: [
        patient(p, 40, "male"),
        immunization(p, 1, "MMR (dose 1)", 14000),
        immunization(p, 2, "MMR (dose 2)", 13000),
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for pid, build in RECORDS.items():
        path = OUT / f"{pid}.json"
        path.write_text(json.dumps(bundle(pid, build(pid)), indent=2) + "\n", encoding="utf-8")
        print("wrote", path.relative_to(OUT.parents[1]))


if __name__ == "__main__":
    main()
