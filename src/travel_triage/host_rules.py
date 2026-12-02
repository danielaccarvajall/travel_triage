"""Host, medication and laboratory rules over the GP record.

Deterministic rules (thresholds and lists in ``config/host_rules.toml``) that
link the GP record (FHIR MedicationStatement, Observation) with the travel
history and with the risk engine's results, for example:

* systemic corticosteroid or biologic + ever stayed in a Strongyloides area
  -> immediate warning of hyperinfection;
* fever after a falciparum area + no antimalarial prescription recorded;
* an NSAID being taken while dengue is possible;
* low platelets, eosinophilia or pancytopenia after travel.

Every alert carries an audit trail: the exact record field, the time since
travel and the rule, so the clinician can see why it fired. This module only
prompts; it never prescribes or orders tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from . import freetext
from .fhir import GpRecord, Lab, Medication
from .patient import Patient, StopKind


@dataclass(frozen=True)
class AuditLine:
    """One line of "why": ``kind`` is record / travel / rule; ``code`` + ``params`` are translated."""

    kind: str
    code: str
    params: dict = field(default_factory=dict, hash=False)


@dataclass
class HostAlert:
    rule: str  # rule id in config/host_rules.toml
    priority: str  # "immediate" or "consider"
    disease_id: str | None
    params: dict
    audit: list[AuditLine]
    source: str = ""

    @property
    def tier(self) -> int:
        """1 for an "immediate" rule (same-day safety action), 2 for "consider"."""
        return 1 if self.priority == "immediate" else 2


@dataclass(frozen=True)
class Exposure:
    """A place the patient stayed, from the triage route or from the GP record."""

    country_code: str
    label: str
    start: date | None
    end: date | None
    from_record: bool


# --------------------------------------------------------------------------- helpers


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "


def med_class(med: Medication, cfg: dict) -> list[str]:
    """Classes (config keys) this medicine belongs to, by name and route."""
    text = _words(med.text)
    out = []
    for cid, spec in cfg["medication_classes"].items():
        if cid in med.classes or any(f" {n} " in text for n in spec["names"]):
            routes = spec.get("routes", [])
            if not routes or med.route.lower() in routes:
                out.append(cid)
    return out


def meds_of(record: GpRecord, cls: str, cfg: dict, active_only: bool = True) -> list[Medication]:
    return [
        m
        for m in record.medications
        if cls in med_class(m, cfg) and (not active_only or m.status in ("active", "intended", "on-hold"))
    ]


def exposures(patient: Patient, record: GpRecord | None, country_name=lambda c: c) -> list[Exposure]:
    """Stays from the triage route (not airport-only transits) and from the GP record."""
    out = [
        Exposure(s.country_code, s.place or country_name(s.country_code), s.arrived, s.left, False)
        for s in patient.route
        if not (s.kind == StopKind.TRANSIT and s.left_airport is not True)
    ]
    if record:
        for t in record.travel:
            same = any(
                e.country_code == t.country_code
                and (e.start is None or t.end is None or e.start <= t.end)
                and (e.end is None or t.start is None or e.end >= t.start)
                for e in out
            )
            if not same:  # the same stay typed at triage is listed once
                out.append(Exposure(t.country_code, t.country_name, t.start, t.end, True))
    return out


def _span(days: int) -> tuple[str, int]:
    """("days" | "months" | "years", n) for a readable time since travel."""
    if days >= 730:
        return "years", round(days / 365)
    if days >= 60:
        return "months", round(days / 30.4)
    return "days", days


def travel_line(e: Exposure, when: date) -> AuditLine:
    params = {"place": e.label, "source": "record" if e.from_record else "triage"}
    if e.end is None:
        return AuditLine("travel", "travel_no_dates", params)
    days = (when - e.end).days
    if days < 0:
        return AuditLine("travel", "travel_during", params)
    unit, n = _span(days)
    return AuditLine("travel", "travel_delta", {**params, "days": f"{days:,}", "n": n, "unit": unit})


def med_line(m: Medication) -> AuditLine:
    if m.source == freetext.SOURCE:
        return AuditLine(
            "free_text", "free_text_med", {"id": m.id, "phrase": m.phrase, "route": m.route or "systemic"}
        )
    return AuditLine(
        "record",
        "record_med",
        {
            "id": m.id,
            "text": m.text,
            "dose": m.dose or "-",
            "route": m.route or "-",
            "start": m.start.isoformat() if m.start else "?",
            "status": m.status,
            "source": m.source or "-",
        },
    )


def lab_value(lab: Lab, limit: float) -> str:
    """The value as shown: the number or, for a result written in words ("low platelets"),
    the side of the limit it is on ("<150"), which reads the same in every language."""
    return {"L": f"<{limit:g}", "H": f">{limit:g}"}.get(lab.qualitative, "") or f"{lab.value:g}"


def lab_line(lab: Lab, flag: str) -> AuditLine:
    if lab.source == freetext.SOURCE:
        return AuditLine(
            "free_text",
            "free_text_lab" if lab.qualitative else "free_text_lab_value",
            {
                "id": lab.id,
                "phrase": lab.phrase,
                "labs": [lab.name],
                "value": f"{lab.value:g}",
                "unit": lab.unit.replace("10^9", "x10^9"),
                "flag": flag,
            },
        )
    return AuditLine(
        "record",
        "record_lab",
        {
            "id": lab.id,
            "name": re.sub(
                r"\s*\[.*$", "", lab.name
            ),  # "Eosinophils [#/volume] in Blood..." -> "Eosinophils"
            "loinc": lab.loinc,
            "value": f"{lab.value:g}",
            "unit": lab.unit,
            "on": lab.on.isoformat() if lab.on else "?",
            "flag": flag,
        },
    )


def _flagged(assessment, disease_id: str):
    for d in assessment.diseases:
        if d.disease.id == disease_id and d.level.value != "not_flagged":
            return d
    return None


def _best_stop_exposure(patient: Patient, d, country_name) -> Exposure | None:
    best = next((f for f in d.findings if f.level == d.level), None)
    if best is None or best.stop_index >= len(patient.route):
        return None
    s = patient.route[best.stop_index]
    return Exposure(s.country_code, s.place or country_name(s.country_code), s.arrived, s.left, False)


# --------------------------------------------------------------------------- rules


def evaluate(
    patient: Patient, record: GpRecord | None, assessment, ref, country_name=lambda c: c
) -> list[HostAlert]:
    """All host / medication / laboratory alerts for this patient (empty without a record)."""
    cfg = ref.settings.get("host")
    if not cfg:
        return []
    # Medicines and results the clinician added from the free text join the record here.
    record = freetext.record_with_free_text(record, patient, cfg)
    if record is None:
        return []
    rules = cfg["rules"]
    when = patient.onset or patient.seen_on
    stays = exposures(patient, record, country_name)
    out: list[HostAlert] = []

    def endemic_stays(did: str) -> list[Exposure]:
        area = ref.endemic.get(did)
        return [e for e in stays if area and e.country_code in area.countries]

    def latest(lab_id: str) -> Lab | None:
        hits = record.labs_by_loinc(cfg["labs"][lab_id]["loinc"])
        return hits[0] if hits else None

    def recent(lab: Lab | None, days: int) -> bool:
        return lab is not None and lab.on is not None and 0 <= (patient.seen_on - lab.on).days <= days

    def rule_line(rule: str) -> AuditLine:
        return AuditLine("rule", f"rule_{rule}", {"source": rules[rule].get("source", "")})

    eos_cfg = cfg["labs"]["eosinophils"]
    high_eos = [lab for lab in record.labs_by_loinc(eos_cfg["loinc"]) if lab.above(eos_cfg["high"])]

    # 1. Immunosuppression + ever stayed in a Strongyloides area (no time limit).
    r = "strongy_immunosuppression"
    if r in rules:
        meds = meds_of(record, "systemic_corticosteroid", cfg) + meds_of(
            record, "biologic_or_immunosuppressant", cfg
        )
        places = endemic_stays(rules[r]["disease"])
        if meds and places:
            audit = [med_line(m) for m in meds] + [travel_line(e, when) for e in places]
            audit += [lab_line(lab, "H") for lab in high_eos[:2]]
            audit.append(rule_line(r))
            out.append(
                HostAlert(
                    r,
                    rules[r]["priority"],
                    rules[r]["disease"],
                    {
                        "meds": ", ".join(dict.fromkeys(m.text for m in meds)),
                        "places": ", ".join(e.label for e in places),
                    },
                    audit,
                    rules[r].get("source", ""),
                )
            )

    # 2. Fever after a falciparum area and no antimalarial in the GP record for that trip.
    r = "no_antimalarial"
    d = _flagged(assessment, rules[r]["disease"]) if r in rules else None
    # Only where the engine rates falciparum a potential exposure (not a "possible
    # match" in a partly endemic country, where the dengue card already asks for films).
    # It needs a real GP record: without one, "no antimalarial recorded" says nothing.
    real_record = record.id != freetext.FREE_TEXT_RECORD_ID
    if real_record and d and d.level.value == "high" and set(patient.symptoms) & {"fever", "chills"}:
        stop = _best_stop_exposure(patient, d, country_name)
        recent_trip = stop and (stop.end is None or (when - stop.end).days <= rules[r]["window_days"])
        covered = [
            m
            for m in meds_of(record, "antimalarial", cfg, active_only=False)
            if stop
            and (m.start is None or stop.end is None or m.start <= stop.end)
            and (m.end is None or stop.start is None or m.end >= stop.start)
        ]
        if recent_trip and not covered:
            out.append(
                HostAlert(
                    r,
                    rules[r]["priority"],
                    d.disease.id,
                    {"place": stop.label},
                    [
                        AuditLine("record", "record_no_antimalarial", {}),
                        travel_line(stop, when),
                        rule_line(r),
                    ],
                    rules[r].get("source", ""),
                )
            )

    # 3. An NSAID or aspirin is being taken while dengue (or a look-alike) is possible.
    r = "nsaid_dengue"
    if r in rules:
        nsaids = meds_of(record, "nsaid_or_aspirin", cfg)
        d = next((x for x in (_flagged(assessment, i) for i in ("dengue", "chikungunya", "zika")) if x), None)
        if nsaids and d:
            stop = _best_stop_exposure(patient, d, country_name)
            audit = (
                [med_line(m) for m in nsaids] + ([travel_line(stop, when)] if stop else []) + [rule_line(r)]
            )
            out.append(
                HostAlert(
                    r,
                    rules[r]["priority"],
                    d.disease.id,
                    {"meds": ", ".join(m.text for m in nsaids), "disease": d.disease.name},
                    audit,
                    rules[r].get("source", ""),
                )
            )

    # 4. Recent low platelets with a travel infection that causes them.
    r = "thrombocytopenia_travel"
    plt = latest("platelets")
    if r in rules and recent(plt, rules[r]["recent_days"]) and plt.below(cfg["labs"]["platelets"]["low"]):
        ds = [x for x in (_flagged(assessment, i) for i in rules[r]["diseases"]) if x]
        if ds:
            stop = _best_stop_exposure(patient, ds[0], country_name)
            audit = [lab_line(plt, "L")] + ([travel_line(stop, when)] if stop else []) + [rule_line(r)]
            out.append(
                HostAlert(
                    r,
                    rules[r]["priority"],
                    None,
                    {
                        "value": lab_value(plt, cfg["labs"]["platelets"]["low"]),
                        "diseases": ", ".join(x.disease.name for x in ds[:4]),
                    },
                    audit,
                    rules[r].get("source", ""),
                )
            )

    # 5. Eosinophilia + ever stayed in a helminth area (unless rule 1 already covers it).
    r = "eosinophilia_tropical"
    if r in rules and high_eos and not any(a.rule == "strongy_immunosuppression" for a in out):
        places = []
        for did in rules[r]["diseases"]:
            places += [e for e in endemic_stays(did) if e not in places]
        if places:
            audit = (
                [lab_line(lab, "H") for lab in high_eos[:2]]
                + [travel_line(e, when) for e in places]
                + [rule_line(r)]
            )
            out.append(
                HostAlert(
                    r,
                    rules[r]["priority"],
                    None,
                    {
                        "value": lab_value(high_eos[0], eos_cfg["high"]),
                        "places": ", ".join(e.label for e in places),
                    },
                    audit,
                    rules[r].get("source", ""),
                )
            )

    # 6. Pancytopenia + a stay in a visceral leishmaniasis area within its incubation period.
    r = "pancytopenia_vl"
    if r in rules:
        hb, wbc = latest("haemoglobin"), latest("wbc")
        hb_low = cfg["labs"]["haemoglobin"]["low_male" if record.sex == "male" else "low"]
        days = rules[r]["recent_days"]
        low = (
            recent(hb, days)
            and recent(wbc, days)
            and recent(plt, days)
            and hb.below(hb_low)
            and wbc.below(cfg["labs"]["wbc"]["low"])
            and plt.below(cfg["labs"]["platelets"]["low"])
        )
        vl = ref.diseases.get(rules[r]["disease"])
        if low and vl:
            limit = vl.incubation_max_days
            places = [e for e in endemic_stays(vl.id) if e.end is None or (when - e.end).days <= limit]
            if places:
                audit = [lab_line(hb, "L"), lab_line(wbc, "L"), lab_line(plt, "L")]
                audit += [travel_line(e, when) for e in places] + [rule_line(r)]
                out.append(
                    HostAlert(
                        r,
                        rules[r]["priority"],
                        vl.id,
                        {"places": ", ".join(e.label for e in places)},
                        audit,
                        rules[r].get("source", ""),
                    )
                )

    for a in out:
        a.audit = _merge_free_text(a.audit)
    out.sort(key=lambda a: a.priority != "immediate")
    return out


def _merge_free_text(audit: list[AuditLine]) -> list[AuditLine]:
    """One line per phrase: "pancytopenia" gives three low results but one audit line."""
    merged: list[AuditLine] = []
    for line in audit:
        prev = next(
            (
                m
                for m in merged
                if line.code == "free_text_lab"
                and m.code == line.code
                and m.params["phrase"] == line.params["phrase"]
                and m.params["flag"] == line.params["flag"]
            ),
            None,
        )
        if prev is None:
            merged.append(line)
        else:
            prev.params["labs"] = prev.params["labs"] + line.params["labs"]
    return merged
