"""Read a simulated GP record (HL7 FHIR R4 JSON Bundle).

In production this would come from GP Connect / the Summary Care Record; for
the prototype the records are synthetic files in ``data/fhir`` (written by
``scripts/build_fhir_records.py``). Only the resources the rules need are read:
Patient, Condition, MedicationStatement, Immunization and Observation
(laboratory results, and travel or residence abroad recorded by the GP).

Each file carries an anchor date in ``meta.tag``; all dates are shifted by
(today - anchor) on loading, so the demo records stay current.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

FHIR_DIR = Path(__file__).resolve().parents[2] / "data" / "fhir"
ANCHOR_SYSTEM = "https://github.com/danielaccarvajall/travel_triage/synthetic-anchor"
ISO_COUNTRY = "urn:iso:std:iso:3166"


@dataclass(frozen=True)
class Condition:
    id: str
    text: str
    onset: date | None
    snomed: str = ""


@dataclass(frozen=True)
class Medication:
    id: str
    text: str
    dose: str
    route: str
    start: date | None
    end: date | None
    status: str  # FHIR: active, completed, stopped, intended...
    source: str = ""
    # Set for a medicine added from the free text (freetext.py): its class is
    # already known, and ``phrase`` is the words the clinician wrote.
    classes: tuple[str, ...] = ()
    phrase: str = ""

    def taken_on(self, day: date) -> bool:
        """Was the medicine being taken on that day (by the recorded period)?"""
        if self.start and day < self.start:
            return False
        return not (self.end and day > self.end)


@dataclass(frozen=True)
class Immunization:
    id: str
    text: str
    on: date | None


@dataclass(frozen=True)
class Lab:
    id: str
    loinc: str
    name: str
    value: float
    unit: str
    on: date | None
    low: float | None = None
    high: float | None = None
    # A result added from the free text (freetext.py). "low platelets" has no
    # number: ``value`` is then NaN and ``qualitative`` holds "L" or "H".
    qualitative: str = ""
    source: str = ""
    phrase: str = ""

    def below(self, limit: float) -> bool:
        return self.qualitative == "L" or (not self.qualitative and self.value < limit)

    def above(self, limit: float) -> bool:
        return self.qualitative == "H" or (not self.qualitative and self.value > limit)


@dataclass(frozen=True)
class TravelEpisode:
    id: str
    country_code: str
    country_name: str
    start: date | None
    end: date | None
    note: str = ""


@dataclass
class GpRecord:
    """The parts of a GP record the travel rules use. ``id`` is the bundle id."""

    id: str
    sex: str = "unknown"
    birth_date: date | None = None
    conditions: list[Condition] = field(default_factory=list)
    medications: list[Medication] = field(default_factory=list)
    immunizations: list[Immunization] = field(default_factory=list)
    labs: list[Lab] = field(default_factory=list)
    travel: list[TravelEpisode] = field(default_factory=list)

    def labs_by_loinc(self, codes) -> list[Lab]:
        """Results with one of these LOINC codes, newest first."""
        hits = [lab for lab in self.labs if lab.loinc in set(codes)]
        return sorted(hits, key=lambda lab: lab.on or date.min, reverse=True)


def _date(value: str | None, shift: timedelta) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value[:10]) + shift


def _anchor(bundle: dict) -> date | None:
    for tag in bundle.get("meta", {}).get("tag", []):
        if tag.get("system") == ANCHOR_SYSTEM:
            return date.fromisoformat(tag["code"])
    return None


def parse_bundle(bundle: dict, today: date | None = None) -> GpRecord:
    """Read a FHIR R4 Bundle into a GpRecord (dates shifted to ``today``)."""
    if bundle.get("resourceType") != "Bundle":
        raise ValueError("expected a FHIR Bundle")
    anchor = _anchor(bundle)
    shift = (today - anchor) if (today and anchor) else timedelta(0)
    rec = GpRecord(bundle.get("id", ""))
    for entry in bundle.get("entry", []):
        r = entry.get("resource", {})
        kind = r.get("resourceType")
        if kind == "Patient":
            rec.sex = r.get("gender", "unknown")
            rec.birth_date = _date(r.get("birthDate"), shift)
        elif kind == "Condition":
            code = r.get("code", {})
            snomed = next((c["code"] for c in code.get("coding", []) if "snomed" in c.get("system", "")), "")
            rec.conditions.append(
                Condition(r["id"], code.get("text", ""), _date(r.get("onsetDateTime"), shift), snomed)
            )
        elif kind == "MedicationStatement":
            period = r.get("effectivePeriod", {})
            dosage = (r.get("dosage") or [{}])[0]
            rec.medications.append(
                Medication(
                    r["id"],
                    r.get("medicationCodeableConcept", {}).get("text", ""),
                    dosage.get("text", ""),
                    dosage.get("route", {}).get("text", ""),
                    _date(period.get("start") or r.get("effectiveDateTime"), shift),
                    _date(period.get("end"), shift),
                    r.get("status", "unknown"),
                    r.get("informationSource", {}).get("display", ""),
                )
            )
        elif kind == "Immunization":
            rec.immunizations.append(
                Immunization(
                    r["id"],
                    r.get("vaccineCode", {}).get("text", ""),
                    _date(r.get("occurrenceDateTime"), shift),
                )
            )
        elif kind == "Observation":
            value = r.get("valueCodeableConcept", {})
            country = next((c for c in value.get("coding", []) if c.get("system") == ISO_COUNTRY), None)
            if country:
                period = r.get("effectivePeriod", {})
                note = " ".join(n.get("text", "") for n in r.get("note", []))
                rec.travel.append(
                    TravelEpisode(
                        r["id"],
                        country["code"],
                        country.get("display", country["code"]),
                        _date(period.get("start"), shift),
                        _date(period.get("end"), shift),
                        note,
                    )
                )
                continue
            q = r.get("valueQuantity")
            coding = next(
                (c for c in r.get("code", {}).get("coding", []) if "loinc" in c.get("system", "")), None
            )
            if q is None or coding is None:
                continue
            rng = (r.get("referenceRange") or [{}])[0]
            rec.labs.append(
                Lab(
                    r["id"],
                    coding["code"],
                    r.get("code", {}).get("text") or coding.get("display", ""),
                    float(q["value"]),
                    q.get("unit", ""),
                    _date(r.get("effectiveDateTime"), shift),
                    rng.get("low", {}).get("value"),
                    rng.get("high", {}).get("value"),
                )
            )
    return rec


def load_record(record_id: str, today: date | None = None, folder: Path = FHIR_DIR) -> GpRecord | None:
    """The synthetic GP record ``data/fhir/<record_id>.json``, or None if there is none."""
    path = folder / f"{record_id}.json"
    if not record_id or not path.is_file():
        return None
    return parse_bundle(json.loads(path.read_text(encoding="utf-8")), today)
