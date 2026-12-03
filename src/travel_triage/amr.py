"""Antimicrobial resistance (AMR): notes on the disease cards and the CPE screening rule.

Three deterministic pieces, all shown with their source so a clinician can check them:

* **Resistance notes** (``config/amr_reference.toml``): a curated table of known
  resistance by disease and country, e.g. artemisinin partial resistance in
  Rwanda or XDR typhoid in Pakistan. A note is attached to a disease card when
  that disease is flagged and the patient stayed in a listed country. The data
  are annual and country-level, never real time, so every note shows its source
  and year.
* **Resistance signals**: a matched outbreak report whose title mentions
  resistance (XDR, MDR, "drug-resistant"...). This is the only part that
  changes with the hourly collector; it shows who published the report (an
  official agency, travel advice or news), which says how much to trust it.
* **CPE screening** (UKHSA): a patient admitted to hospital abroad in the last
  12 months should be considered for carbapenemase-producing Enterobacterales
  (CPE) screening on admission. A record and medication check in Tier 2.

Nothing here changes a disease's category or tier: resistance changes how a
disease is treated or tested, not how likely it is.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

from .host_rules import AuditLine, Exposure, HostAlert, travel_line
from .patient import Patient, StopKind

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "amr_reference.toml"

KINDS = ("drug", "diagnostic")
STATUSES = ("confirmed", "suspected", "intrinsic")

# Words in a report title that mean it is about resistance. Whole words, any case.
SIGNAL = re.compile(
    r"\b(?:xdr|mdr|extensively[- ]drug[- ]resistant|multi-?drug[- ]resistant|drug[- ]resistant|"
    r"antimicrobial resistance|antibiotic resistance|resistant to|resistance to|"
    r"carbapenemase|carbapenem[- ]resistant|artemisinin resistance|amr)\b",
    re.IGNORECASE,
)

CPE_RULE = "cpe_screen"
CPE_EXPOSURE = "hospital_abroad"
CPE_SOURCE = "https://www.gov.uk/government/publications/actions-to-contain-carbapenemase-producing-enterobacterales-cpe"
CPE_WINDOW_DAYS = 365


@dataclass(frozen=True)
class AmrNote:
    """One row of ``config/amr_reference.toml``."""

    id: str
    disease: str
    kind: str
    countries: frozenset[str]
    status: str
    precision: str
    finding: str
    action: str
    source: str
    source_url: str
    year: int

    def applies_to(self, country_code: str) -> bool:
        return "*" in self.countries or country_code in self.countries


@dataclass
class ResistanceNote:
    """A reference note that matched this patient: where, and the audit trail."""

    note: AmrNote
    places: list[str]
    stop_indices: list[int]
    audit: list[AuditLine] = field(default_factory=list)


@dataclass(frozen=True)
class ResistanceSignal:
    """A matched outbreak report whose title mentions resistance."""

    title: str
    source: str
    published: date | None
    authority: str  # who published it (official agency ... news): how much to trust it
    url: str


def load_notes(path: Path = CONFIG_FILE, diseases=None) -> tuple[AmrNote, ...]:
    """Read and check the table. ``diseases``: known disease ids, to catch typos."""
    if not path.is_file():
        return ()
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    out, seen = [], set()
    for spec in raw.get("note", []):
        note = AmrNote(
            spec["id"],
            spec["disease"],
            spec["kind"],
            frozenset(spec["countries"]),
            spec["status"],
            spec.get("precision", "country"),
            spec["finding"].strip(),
            spec["action"].strip(),
            spec["source"],
            spec["source_url"],
            int(spec["year"]),
        )
        where = f"amr_reference.toml [{note.id}]"
        if note.id in seen:
            raise ValueError(f"{where}: duplicate id")
        seen.add(note.id)
        if diseases is not None and note.disease not in diseases:
            raise ValueError(f"{where}: unknown disease {note.disease!r}")
        if note.kind not in KINDS or note.status not in STATUSES:
            raise ValueError(f"{where}: kind must be one of {KINDS}, status one of {STATUSES}")
        if not note.countries or any(c != "*" and not re.fullmatch(r"[A-Z]{2}", c) for c in note.countries):
            raise ValueError(f"{where}: countries must be ISO alpha-2 codes or '*'")
        if not note.source_url.startswith("https://"):
            raise ValueError(f"{where}: source_url must be an https link")
        out.append(note)
    return tuple(out)


@lru_cache(maxsize=1)
def default_notes() -> tuple[AmrNote, ...]:
    return load_notes()


def _stop_exposure(stop, label: str) -> Exposure:
    return Exposure(stop.country_code, label, stop.arrived, stop.left, False)


def resistance_notes(d, patient: Patient, notes=None, country_name=lambda c: c) -> list[ResistanceNote]:
    """Notes for one flagged disease (a ``rules.DiseaseAssessment``), from the stops it matched."""
    notes = default_notes() if notes is None else notes
    if d.level.value == "not_flagged":
        return []
    when = patient.onset or patient.seen_on
    out = []
    for note in notes:
        if note.disease != d.disease.id:
            continue
        places, idx, audit, matched = [], [], [], []
        for f in d.findings:
            if f.level.value == "not_flagged" or f.stop_index >= len(patient.route) or f.stop_index in idx:
                continue
            stop = patient.route[f.stop_index]
            # An airport-only transit is not where the infection would be acquired.
            if stop.is_airside_transit or not note.applies_to(stop.country_code):
                continue
            label = stop.place or country_name(stop.country_code)
            if stop.country_code not in matched:
                matched.append(stop.country_code)
            places.append(label)
            idx.append(f.stop_index)
            audit.append(travel_line(_stop_exposure(stop, label), when))
        if places:
            audit.append(
                AuditLine(
                    "rule",
                    "amr_reference_any" if "*" in note.countries else "amr_reference",
                    # The countries of this trip that the row lists, by name, and how many it
                    # lists in all: readable at a glance, unlike the full list of ISO codes.
                    {
                        "id": note.id,
                        "matched": ", ".join(country_name(c) for c in matched),
                        "k": len(matched),
                        "n": len(note.countries - {"*"}),
                        "source": note.source,
                        "year": note.year,
                    },
                )
            )
            out.append(ResistanceNote(note, places, idx, audit))
    # Treatment notes first, then test notes.
    out.sort(key=lambda r: (r.note.kind != "drug", r.note.status != "confirmed"))
    return out


def resistance_signals(d, limit: int = 3) -> list[ResistanceSignal]:
    """Matched reports for this disease whose title mentions resistance, newest first."""
    seen, out = set(), []
    for e in sorted(d.evidence, key=lambda e: e.alert.published or date.min, reverse=True):
        a = e.alert
        if a.alert_id in seen or not SIGNAL.search(a.title or ""):
            continue
        seen.add(a.alert_id)
        out.append(ResistanceSignal(a.title, a.source_label, a.published, a.source_authority, a.url))
    return out[:limit]


def cpe_alert(patient: Patient, country_name=lambda c: c) -> HostAlert | None:
    """UKHSA: consider CPE screening on admission after an inpatient stay abroad in the last 12 months."""
    if CPE_EXPOSURE not in patient.exposures:
        return None
    stays = [
        s
        for s in patient.route
        if not (s.kind == StopKind.TRANSIT and s.left_airport is not True)
        and (
            s.left is None
            or 0 <= (patient.seen_on - s.left).days <= CPE_WINDOW_DAYS
            or s.left > patient.seen_on
        )
    ]
    when = patient.onset or patient.seen_on
    labels = [s.place or country_name(s.country_code) for s in stays]
    audit = [AuditLine("triage", "triage_hospital_abroad", {})]
    audit += [travel_line(_stop_exposure(s, label), when) for s, label in zip(stays, labels, strict=True)]
    audit.append(AuditLine("rule", f"rule_{CPE_RULE}", {"source": CPE_SOURCE}))
    return HostAlert(
        CPE_RULE,
        "consider",
        None,
        {"places": ", ".join(labels) if labels else "-"},
        audit,
        CPE_SOURCE,
    )


def apply(assessment, patient: Patient, notes=None, country_name=lambda c: c) -> None:
    """Attach notes and signals to each flagged disease, and add the CPE check (Tier 2)."""
    for d in assessment.diseases:
        d.resistance = resistance_notes(d, patient, notes, country_name)
        d.resistance_signals = resistance_signals(d) if d.level.value != "not_flagged" else []
    cpe = cpe_alert(patient, country_name)
    if cpe is not None:
        assessment.host_alerts.append(cpe)
