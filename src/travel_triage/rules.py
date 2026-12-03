"""The explainable, rule-based risk engine.

For every disease in the reference table, and every place on the patient's
route, the engine asks four questions. Each answer becomes a written reason
the clinician can check:

1. **Link**: is there a reason this disease could have been caught there?
   * an *outbreak report* (WHO, CDC, ECDC...) at that place whose period
     overlaps the stay, or
   * the place is in an *endemic area* (config/endemic_areas.toml).
2. **Timing**: does symptom onset fall inside the incubation period?
   Exposure could have happened on any day of the stay, so the onset must be
   at least ``incubation_min`` days after arriving and at most
   ``incubation_max + margin`` days after leaving.
3. **Symptoms**: are the recorded symptoms typical of the disease?
   (keywords of each symptom are searched in the table's key_symptoms text)
4. **Modifiers**: exposures that make it likelier (mosquito bites, fresh
   water...), vaccines that make it less likely, airport-only transits.

Classification (deliberately simple, so it can be explained in one line).
"Specific" symptoms are those other than fever, chills, headache, muscle
pain, fatigue and vomiting, which fit almost every infection.

* **NOT FLAGGED** (shown, with the reason, under "considered") if timing is
  impossible, not one recorded symptom is a feature of the disease, or the
  disease is caught only through a specific route (a bite, fresh water, ticks,
  close contact) that the patient did not report.
* Symptoms are a modifier, not a filter: a disease that the place, dates and
  incubation make possible stays listed (at least **LOW**) even when the only
  fitting symptoms are non-specific (clinical advice, 3 Dec 2026).
* **HIGH** if any of:
  - an outbreak near a visited place + a specific symptom, a matching
    exposure, or a *must-not-miss* disease (e.g. Ebola);
  - a *must-not-miss* disease, in season, with a specific symptom or a
    matching exposure (falciparum malaria: fever alone is enough);
  - strong symptoms (2 or more, at least one specific) + a matching exposure;
  - 2 or more specific symptoms;
  - animal bite in a rabies-endemic country.
  Diseases spread by close contact (Ebola, Lassa, MERS...) also need a
  matching exposure for HIGH, as in the UK viral haemorrhagic fever
  risk assessment.
* otherwise **LOW** (possible, but weaker evidence).

This engine prompts the clinician. It does not diagnose, and symptoms may
have nothing to do with travel.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import Enum

from . import amr, host_rules
from .alerts import AlertPlace, OutbreakAlert
from .patient import Patient, Stop
from .reference import Disease, LocalArea, Reference, months_between


class Level(str, Enum):
    HIGH = "high"
    LOW = "low"
    NOT_FLAGGED = "not_flagged"  # considered and set aside, with the reason shown

    @property
    def rank(self) -> int:
        return {"high": 0, "low": 1, "not_flagged": 2}[self.value]


class Timing(str, Enum):
    COMPATIBLE = "compatible"
    TOO_EARLY = "too_early"
    TOO_LATE = "too_late"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Reason:
    """One explanation line. ``code`` selects the sentence in locales/*.json."""

    code: str
    kind: str  # "for" (raises risk), "against" (lowers it), "info"
    params: dict = field(default_factory=dict)

    def __hash__(self) -> int:
        return hash((self.code, self.kind, tuple(sorted((k, str(v)) for k, v in self.params.items()))))


@dataclass
class Evidence:
    """An outbreak report that matches a stop on the route."""

    alert: OutbreakAlert
    place: AlertPlace
    stop_index: int
    distance_km: float | None
    context_only: bool = False
    # A country only found in the text of a report that names many countries
    # (see [alerts] multi_country_min): shown, but not an outbreak at that place.
    summary_mention: bool = False

    @property
    def counts_as_case_report(self) -> bool:
        return not (self.context_only or self.summary_mention)


@dataclass
class StopFinding:
    """The engine's answer for one (disease, stop) pair."""

    stop_index: int
    stop_label: str
    link: str  # "outbreak", "outbreak_far", "endemic"
    endemic_partial: bool
    timing: Timing
    level: Level
    reasons: list[Reason]
    evidence: list[Evidence]


@dataclass
class DiseaseAssessment:
    disease: Disease
    level: Level
    findings: list[StopFinding]
    matched_symptoms: list[str]
    matched_exposures: list[str]
    must_not_miss: bool
    modifiers: list[Reason] = field(default_factory=list)  # vaccines, prophylaxis
    # Fixed safety notes ([safety] in risk_rules.toml), e.g. "avoid_nsaids" for dengue.
    # Shown on the card whenever the disease is flagged.
    safety: list[str] = field(default_factory=list)
    # Set by an "immediate" host / medication rule (host_rules.py), e.g. steroids
    # started after living in a Strongyloides area: same-day action.
    escalated_by: list[str] = field(default_factory=list)
    # Antimicrobial resistance (amr.py): reference notes for the places this disease
    # matched (amr.ResistanceNote) and matched reports that mention resistance
    # (amr.ResistanceSignal). They change treatment and testing, never the level or tier.
    resistance: list = field(default_factory=list)
    resistance_signals: list = field(default_factory=list)
    # Immediate isolation if suspected ([classification] isolate). A separate question
    # from "act today": falciparum malaria is act-today but needs no isolation in the UK.
    isolate: bool = False
    # Contact Infectious Diseases without delay ([classification] call_id_now).
    call_id_now: bool = False

    @property
    def reasons(self) -> list[Reason]:
        """Reasons of the stops that gave the final level, plus modifiers, without repeats."""
        seen, out = set(), []
        for f in self.findings:
            if f.level != self.level:
                continue
            for r in f.reasons + self.modifiers:
                if r not in seen:
                    seen.add(r)
                    out.append(r)
        return out

    @property
    def evidence(self) -> list[Evidence]:
        return [e for f in self.findings for e in f.evidence]

    @property
    def category(self) -> str:
        """How the travel history matches, as shown to the clinician (not a probability):
        "potential_exposure" (HIGH), "possible_match" (LOW), "no_match" (set aside) or
        "insufficient" (flagged, but the timing could not be checked: dates or onset missing)."""
        if self.level != Level.NOT_FLAGGED and all(f.timing == Timing.UNKNOWN for f in self.findings):
            return "insufficient"
        return {Level.HIGH: "potential_exposure", Level.LOW: "possible_match"}.get(self.level, "no_match")

    @property
    def act_today(self) -> bool:
        """A must-not-miss disease with a potential exposure: same-day action. A warning,
        separate from the category, never a probability."""
        return bool(self.escalated_by) or (self.must_not_miss and self.level == Level.HIGH)

    @property
    def tier(self) -> int | None:
        """Where the card sits on the Travel Triage Card (the brief's tiers):
        1 = immediate action / isolation / urgent test: ``act_today``, or a potential
        exposure with a same-day medication-safety note (e.g. avoid NSAIDs in dengue);
        2 = consider in the differential (a potential exposure: travel, timing and
        symptoms fit); 3 = routine / low likelihood (a possible match only; collapsed).
        None when the disease was set aside. The category stays on the card as a label."""
        if self.level == Level.NOT_FLAGGED:
            return None
        if self.act_today or (self.level == Level.HIGH and self.safety):
            return 1
        return 2 if self.level == Level.HIGH else 3


# Which block of the card each reason belongs to.
EVIDENCE_BLOCKS: dict[str, tuple[str, ...]] = {
    "alert": (
        "link_outbreak",
        "link_outbreak_far",
        "link_endemic",
        "link_endemic_partial",
        "local_risk",
        "local_no_risk",
        "altitude_no_risk",
        "grid_risk",
        "grid_no_risk",
        "context_advice",
        "summary_mention",
        "in_season",
        "out_of_season",
    ),
    "timing": (
        "timing_ok",
        "timing_too_late",
        "timing_too_early",
        "timing_unknown_onset",
        "timing_unknown_dates",
    ),
    "symptoms": ("symptoms_match", "symptoms_none", "unspecific_only", "must_not_miss"),
}


def evidence_block(code: str) -> str:
    """ "alert", "timing", "symptoms" or "exposure" (exposures, vaccines, prophylaxis, transits)."""
    for block, codes in EVIDENCE_BLOCKS.items():
        if code in codes:
            return block
    return "exposure"


@dataclass
class HcidScreen:
    """Fever within the screening window of a place with a viral haemorrhagic fever.

    Always shown when it applies, whatever the season: the UKHSA (ACDP) risk
    assessment asks these questions before the patient is placed on a ward.
    """

    stops: list[str]  # where (labels)
    diseases: list[str]  # which VHFs are endemic or reported there (names)
    days_since: int | None  # days from leaving the most recent of those stops to onset
    off_season: list[str] = field(default_factory=list)  # names of diseases out of their peak season
    source: str = ""
    # Possible-VHF criteria the record already meets ("outbreak", "rural", "bats_caves",
    # "tick", "livestock"): the app then says "isolate now" instead of asking.
    met: list[str] = field(default_factory=list)
    met_diseases: list[str] = field(default_factory=list)  # disease ids those criteria point at

    @property
    def isolate_now(self) -> bool:
        return bool(self.met)


@dataclass
class Assessment:
    diseases: list[DiseaseAssessment]
    margin_days: int
    hcid_screen: HcidScreen | None = None
    host_alerts: list = field(default_factory=list)  # host_rules.HostAlert, from the GP record

    def by_level(self, level: Level) -> list[DiseaseAssessment]:
        return [d for d in self.diseases if d.level == level]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _no_risk_code(params: dict) -> str:
    if "layer" in params:
        return "grid_no_risk"
    return "altitude_no_risk" if "elevation" in params else "local_no_risk"


def _risk_code(params: dict) -> str:
    return "grid_risk" if "layer" in params else "local_risk"


def timing_date_bounds(stop: Stop) -> tuple[date | None, date | None]:
    """Arrival and departure used for timing, using the known date if only one is available."""
    return stop.arrived or stop.left, stop.left or stop.arrived


def check_timing(stop: Stop, onset: date | None, disease: Disease, margin_days: int) -> tuple[Timing, Reason]:
    """Is onset compatible with exposure on any day of the stay?"""
    label = {"stop": stop.place or stop.country_code}
    if onset is None:
        return Timing.UNKNOWN, Reason("timing_unknown_onset", "info", label)
    first, last = timing_date_bounds(stop)
    if first is None:
        return Timing.UNKNOWN, Reason("timing_unknown_dates", "info", label)
    since_first = (onset - first).days  # longest possible incubation
    since_last = (onset - last).days  # shortest possible incubation
    lo, hi = disease.incubation_min_days, disease.incubation_max_days
    params = {
        **label,
        "first": since_first,
        "last": since_last,
        "min": _fmt(lo),
        "max": _fmt(hi),
        "margin": margin_days,
    }
    if since_first < lo:
        return Timing.TOO_EARLY, Reason("timing_too_early", "against", params)
    if since_last > hi + margin_days:
        return Timing.TOO_LATE, Reason("timing_too_late", "against", params)
    return Timing.COMPATIBLE, Reason("timing_ok", "for", params)


def _fmt(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


def alert_window(alert: OutbreakAlert, ref: Reference) -> tuple[date, date]:
    """Period during which a report is evidence of circulation.

    From ``lead_days`` before publication (outbreaks are reported late) to
    the end date the source gives, or else ``validity_days`` after
    publication (a rule of this app, shown to the clinician as such).
    """
    lead, validity = ref.alert_window_days(alert.source)
    start = alert.published - timedelta(days=lead)
    end = alert.ends if alert.ends else alert.published + timedelta(days=validity)
    return start, end


AUTHORITY_RANK = {"official_agency": 0, "government_advisory": 1, "secondary": 2, "news": 3}


def alert_overlaps_stay(alert: OutbreakAlert, stop: Stop, ref: Reference) -> bool:
    """Does the stay intersect [published - lead, published + validity]?"""
    if alert.published is None:
        return True
    start, end = alert_window(alert, ref)
    first, last = stop.arrived or stop.left, stop.left or stop.arrived
    if first is None:
        return True  # dates missing: keep the alert, the follow-up asks for dates
    return first <= end and last >= start


def match_alerts(
    disease_id: str, stop: Stop, stop_index: int, alerts: list[OutbreakAlert], ref: Reference
) -> list[Evidence]:
    context_sources = set(ref.settings["alerts"]["context_only_sources"])
    multi_min = ref.settings["alerts"].get("multi_country_min", 0)
    out = []
    for a in alerts:
        if a.disease_id != disease_id or not alert_overlaps_stay(a, stop, ref):
            continue
        many = bool(multi_min) and len({p.country_code for p in a.places if p.country_code}) >= multi_min
        for p in a.places:
            if p.country_code != stop.country_code:
                continue
            dist = None
            if (
                stop.place_found
                and p.precision in ("city", "admin1")
                and p.lat is not None
                and stop.lat is not None
            ):
                dist = round(haversine_km(stop.lat, stop.lon, p.lat, p.lon))
            mention = many and is_text_only_country(p)
            out.append(Evidence(a, p, stop_index, dist, a.is_advice or a.source in context_sources, mention))
    return out


def is_text_only_country(p: AlertPlace) -> bool:
    """A whole-country place that the collector only found in the report's text."""
    return p.precision == "country" and p.basis == "country_text" and p.method != "title"


def fill_missing_dates(route: list[Stop]) -> list[Stop]:
    """Copy of the route where a missing date is taken from the neighbouring stop.

    If the patient arrived in Zanzibar on 1 Oct and the next stop starts on
    10 Oct, they most likely left Zanzibar on 10 Oct. Using that is better than
    ignoring the stay; the follow-up prompts still ask for the real date.
    """
    out = []
    for i, s in enumerate(route):
        arrived, left = s.arrived, s.left
        if arrived is None and i > 0 and route[i - 1].left:
            arrived = route[i - 1].left
        if left is None and i + 1 < len(route) and route[i + 1].arrived:
            left = route[i + 1].arrived
        out.append(replace(s, arrived=arrived, left=left))
    return out


# --------------------------------------------------------------------------
# the engine
# --------------------------------------------------------------------------


def assess(
    patient: Patient,
    alerts: list[OutbreakAlert],
    ref: Reference,
    margin_days: int | None = None,
    country_name: Callable[[str], str] = lambda c: c,
) -> Assessment:
    margin = ref.settings["timing"]["incubation_margin_days"] if margin_days is None else margin_days
    far_km = ref.settings["alerts"]["far_km"]
    results = []

    route = fill_missing_dates(patient.route)

    for did, disease in ref.diseases.items():
        compatible = ref.compatible_symptoms(did)
        symptoms = [s for s in patient.symptoms if s in compatible]
        specific = [s for s in symptoms if s not in ref.generic_symptoms]
        strong = len(symptoms) >= 2 and len(specific) >= 1
        very_specific = len(specific) >= 2
        exposures = [e for e in patient.exposures if e in ref.exposures_for(did)]
        mnm = did in ref.must_not_miss
        # The minimum for a higher tier when nothing more specific fits: fever (or chills).
        febrile = bool({"fever", "chills"} & set(patient.symptoms))
        bite_rabies = did == "rabies" and "animal_bite" in patient.exposures

        findings = []
        for i, stop in enumerate(route):
            label = stop.place or country_name(stop.country_code)
            cname = country_name(stop.country_code)
            evidence = match_alerts(did, stop, i, alerts, ref)
            case_evidence = [e for e in evidence if e.counts_as_case_report]
            area = ref.endemic.get(did)
            endemic = bool(area and stop.country_code in area.countries)
            partial = bool(endemic and stop.country_code in area.partial)
            # City-level refinement (config/local_areas.toml): e.g. no malaria in
            # Bogotá (altitude), but a known transmission area in Buenaventura.
            local = (
                ref.local_area(did, stop.country_code, stop.lat, stop.lon, stop.place_found)
                if endemic
                else None
            )
            local_params = {"stop": label, "reason": local.reason, "source": local.source} if local else {}
            # Altitude rule for every town in the world (GeoNames elevation), unless a
            # hand-checked entry above says otherwise.
            limit = ref.altitude_limit(did)
            if endemic and not local and limit and stop.elevation_m is not None and stop.elevation_m >= limit:
                local = LocalArea(stop.country_code, label, (), frozenset({did}), "none", "", "")
                local_params = {"stop": label, "elevation": f"{stop.elevation_m:,}", "limit": f"{limit:,}"}
            # World risk maps, town by town (config/risk_grids.toml), where neither a
            # hand-checked entry nor the altitude rule above applies.
            grid = (
                ref.grid_estimate(did, stop.country_code, stop.lat, stop.lon, stop.place_found)
                if endemic
                else None
            )
            if endemic and not local and grid:
                local = LocalArea(
                    stop.country_code, label, (), frozenset({did}), "none" if grid.no_risk else "risk", "", ""
                )
                local_params = {
                    "stop": label,
                    "value": grid.shown,
                    "layer": grid.title,
                    "source": grid.source,
                }
            if local and local.effect == "none":
                endemic = partial = False
            elif local:
                partial = False

            reasons: list[Reason] = []
            near = [e for e in case_evidence if e.distance_km is None or e.distance_km <= far_km]
            if near:
                link = "outbreak"
                best = min(near, key=lambda e: AUTHORITY_RANK.get(e.alert.source_authority, 9))
                reasons.append(
                    Reason(
                        "link_outbreak",
                        "for",
                        {
                            "stop": label,
                            "n": len({e.alert.alert_id for e in near}),
                            "authority": best.alert.source_authority,
                        },
                    )
                )
            elif case_evidence:
                link = "outbreak_far"
                closest = min(case_evidence, key=lambda e: e.distance_km)
                reasons.append(
                    Reason(
                        "link_outbreak_far",
                        "for",
                        {
                            "stop": label,
                            "country": cname,
                            "km": closest.distance_km,
                            "place": closest.place.label,
                        },
                    )
                )
            elif endemic:
                link = "endemic"
            elif local:
                # The country is endemic but this place is not: show why it was set aside.
                timing, _ = check_timing(stop, patient.onset, disease, margin)
                findings.append(
                    StopFinding(
                        i,
                        label,
                        "local_none",
                        False,
                        timing,
                        Level.NOT_FLAGGED,
                        [Reason(_no_risk_code(local_params), "against", local_params)],
                        evidence,
                    )
                )
                continue
            elif any(e.summary_mention for e in evidence):
                # Only named in a multi-country summary: listed as set aside, with the reason.
                timing, _ = check_timing(stop, patient.onset, disease, margin)
                e = next(e for e in evidence if e.summary_mention)
                findings.append(
                    StopFinding(
                        i,
                        label,
                        "summary_mention",
                        False,
                        timing,
                        Level.NOT_FLAGGED,
                        [
                            Reason(
                                "summary_mention",
                                "against",
                                {"source": e.alert.source_label, "country": cname},
                            )
                        ],
                        evidence,
                    )
                )
                continue
            else:
                continue  # no reason to think this disease was caught here

            if local and local.effect == "none":
                reasons.append(Reason(_no_risk_code(local_params), "info", local_params))
            if endemic and local:
                reasons.append(Reason(_risk_code(local_params), "for", local_params))
            elif endemic:
                reasons.append(
                    Reason("link_endemic_partial" if partial else "link_endemic", "for", {"country": cname})
                )
                in_season = ref.in_season(did, stop.country_code, months_between(stop.arrived, stop.left))
                if in_season is True:
                    reasons.append(Reason("in_season", "for", {"stop": label}))
                elif in_season is False:
                    reasons.append(Reason("out_of_season", "against", {"stop": label}))
            for e in evidence:
                if e.context_only:
                    reasons.append(
                        Reason("context_advice", "info", {"source": e.alert.source_label, "country": cname})
                    )
                    break
            for e in evidence:
                if e.summary_mention and not e.context_only:
                    reasons.append(
                        Reason("summary_mention", "info", {"source": e.alert.source_label, "country": cname})
                    )
                    break

            timing, timing_reason = check_timing(stop, patient.onset, disease, margin)
            reasons.append(timing_reason)
            if symptoms:
                reasons.append(Reason("symptoms_match", "for", {"symptoms": symptoms}))
            else:
                reasons.append(Reason("symptoms_none", "against", {}))
            if exposures:
                reasons.append(Reason("exposure_match", "for", {"exposures": exposures}))

            # --- classification -------------------------------------------
            # Whether a disease is listed depends on place, dates and incubation only
            # (clinical advice, 3 Dec 2026: early symptoms are non-specific). Symptoms
            # are a modifier: they raise a card to a higher tier and are explained on it,
            # but they never remove a disease that the travel history makes possible.
            fever_enough = did in ref.fever_alone_enough and febrile
            weak_symptoms = not symptoms or (not specific and not exposures and not fever_enough)
            if timing in (Timing.TOO_EARLY, Timing.TOO_LATE) and not bite_rabies:
                level = Level.NOT_FLAGGED
            elif not symptoms and not bite_rabies and not exposures and not (link == "outbreak" and mnm):
                # Not one recorded symptom is among this disease's features (e.g. cholera in a
                # patient with fever but no diarrhoea): set aside, with the reason shown.
                level = Level.NOT_FLAGGED
            elif (
                weak_symptoms
                and not bite_rabies
                and not exposures
                and (did in ref.route_required or did in ref.exposure_required)
            ):
                # Caught only through a specific route the patient did not report.
                level = Level.NOT_FLAGGED
                reasons.append(
                    Reason("exposure_needed", "against", {"exposures": sorted(ref.exposures_for(did))})
                )
            elif weak_symptoms and not bite_rabies and not (link == "outbreak" and mnm and febrile):
                # Possible from the travel history, but nothing else points to it: keep it
                # in view as a possible match (Tier 3), with the reason.
                level = Level.LOW
                if symptoms:
                    reasons.append(Reason("unspecific_only", "against", {}))
            else:
                out_of_season = any(r.code == "out_of_season" for r in reasons)
                high = False
                if bite_rabies and endemic:
                    high = True
                    reasons.append(Reason("rabies_bite", "for", {}))
                elif link == "outbreak" and (specific or exposures or (mnm and febrile)):
                    high = True
                    if mnm and not (specific or exposures):
                        reasons.append(Reason("must_not_miss", "for", {}))
                elif mnm and not out_of_season and (specific or exposures or fever_enough):
                    high = True
                    reasons.append(Reason("must_not_miss", "for", {}))
                elif strong and exposures:
                    high = True
                elif very_specific:
                    high = True
                if high and did in ref.exposure_required and not exposures and not bite_rabies:
                    high = False
                    reasons.append(Reason("exposure_required", "against", {}))
                level = Level.HIGH if high else Level.LOW

                if level == Level.HIGH and stop.is_airside_transit and not bite_rabies:
                    level = Level.LOW
                    reasons.append(Reason("airside_transit", "against", {"stop": label}))
                elif stop.is_airside_transit:
                    reasons.append(Reason("airside_transit_note", "info", {"stop": label}))
                # Partly endemic countries (e.g. malaria only in rural areas):
                # stay LOW unless the patient went rural / off the usual routes.
                if (
                    level == Level.HIGH
                    and link == "endemic"
                    and partial
                    and "rural" not in patient.exposures
                    and not bite_rabies
                ):
                    level = Level.LOW
                    reasons.append(Reason("partial_cap", "against", {"country": cname}))

            findings.append(StopFinding(i, label, link, partial, timing, level, reasons, evidence))

        if not findings:
            continue
        level = min((f.level for f in findings), key=lambda lv: lv.rank)

        # Patient-level modifiers (apply once per disease).
        extra: list[Reason] = []
        for v in ref.vaccines_for(did):
            if v.id in patient.vaccines:
                if v.downgrade and level == Level.HIGH:
                    level = Level.LOW
                    extra.append(Reason("vaccinated_downgrade", "against", {"vaccine": v.label}))
                else:
                    extra.append(Reason("vaccinated_note", "against", {"vaccine": v.label}))
        if did.startswith("malaria") and level != Level.NOT_FLAGGED:
            if patient.malaria_prophylaxis == "yes":
                extra.append(Reason("prophylaxis_yes", "info", {}))
            elif patient.malaria_prophylaxis == "no":
                extra.append(Reason("prophylaxis_no", "for", {}))
        for f in findings:  # keep stop levels consistent with a vaccine downgrade
            if f.level.rank < level.rank:
                f.level = level

        safety = list(ref.settings.get("safety", {}).get(did, []))
        d_out = DiseaseAssessment(disease, level, findings, symptoms, exposures, mnm, extra, safety)
        d_out.isolate = did in ref.isolate
        d_out.call_id_now = did in ref.call_id_now
        results.append(d_out)

    # "Rule out malaria" only when the route also has a malaria link.
    malaria_link = any(d.disease.id.startswith("malaria") and d.findings for d in results)
    for d in results:
        if not malaria_link and "rule_out_malaria" in d.safety:
            d.safety.remove("rule_out_malaria")

    out = Assessment(results, margin, hcid_screen(patient, route, alerts, ref, country_name))
    # A possible viral haemorrhagic fever (PHE criteria met by the record): the card of
    # the disease the criterion points at moves to Tier 1 (isolate now), even when it
    # was out of season or had only a weak link. It is never hidden.
    hs = out.hcid_screen
    if hs is not None and hs.met_diseases:
        for d in results:
            if d.disease.id not in hs.met_diseases:
                continue
            if d.level == Level.NOT_FLAGGED:
                d.level = Level.LOW
                for f in d.findings:
                    if f.timing not in (Timing.TOO_EARLY, Timing.TOO_LATE):
                        f.level = Level.LOW
            d.escalated_by.append("vhf_criteria")
            d.modifiers.append(Reason("vhf_criteria", "for", {"criteria": list(hs.met)}))
    # GP record (FHIR): medication, laboratory and host rules. An "immediate" alert
    # makes the disease it names "act today" when the engine already rates it a
    # potential exposure; it never raises the category itself.
    out.host_alerts = host_rules.evaluate(patient, patient.record, out, ref, country_name)
    for h in out.host_alerts:
        if h.priority != "immediate" or not h.disease_id:
            continue
        for d in results:
            if d.disease.id == h.disease_id and d.level == Level.HIGH:
                d.escalated_by.append(h.rule)
    # Resistance notes on the cards, and the CPE screening check (Tier 2).
    amr.apply(out, patient, ref.amr_notes, country_name)
    results.sort(
        key=lambda d: (
            d.level.rank,
            not d.act_today,
            not d.must_not_miss,
            not any(f.link == "outbreak" for f in d.findings),
            d.disease.name,
        )
    )
    return out


def hcid_screen(
    patient: Patient,
    route: list[Stop],
    alerts: list[OutbreakAlert],
    ref: Reference,
    country_name: Callable[[str], str] = lambda c: c,
) -> HcidScreen | None:
    """Fever within ``window_days`` of leaving a place where a viral haemorrhagic
    fever is endemic or reported ([hcid_screen] in risk_rules.toml).

    Deliberately independent of the disease classification above: a Lassa card can
    be set aside ("only non-specific symptoms", "out of season") while the screen
    still has to be asked, because the questions are what reveal the exposure.
    """
    cfg = ref.settings.get("hcid_screen")
    if not cfg or not set(patient.symptoms) & set(cfg.get("trigger_symptoms", ["fever"])):
        return None
    window = cfg.get("window_days", 21)
    when = patient.onset or patient.seen_on
    filo = set(cfg.get("filovirus_countries", []))
    criteria = cfg.get("criteria", {})
    met: list[str] = []
    met_diseases: list[str] = []

    def meet(code: str, did: str) -> None:
        if code not in met:
            met.append(code)
        if did not in met_diseases:
            met_diseases.append(did)

    stops, names, off_season, gaps = [], [], [], []
    for i, stop in enumerate(route):
        if stop.is_airside_transit:
            continue
        last = stop.left or stop.arrived
        # Onset during the stay or up to `window` days after leaving. Unknown dates
        # count: the screen is cheap, a missed VHF is not.
        if last is not None and (when - last).days > window:
            continue
        found = []
        for did in cfg.get("diseases", []):
            if did not in ref.diseases:
                continue
            area = ref.endemic.get(did)
            endemic = bool(area and stop.country_code in area.countries) or (
                did in ("ebola", "marburg") and stop.country_code in filo
            )
            reported = any(e.counts_as_case_report for e in match_alerts(did, stop, i, alerts, ref))
            if endemic or reported:
                found.append(did)
                if reported:
                    meet("outbreak", did)
                for exposure, diseases in criteria.items():
                    if did in diseases and exposure in patient.exposures:
                        meet(exposure, did)
                if (
                    endemic
                    and ref.in_season(did, stop.country_code, months_between(stop.arrived, stop.left))
                    is False
                ):
                    off_season.append(ref.diseases[did].name)
        if found:
            stops.append(stop.place or country_name(stop.country_code))
            names += [ref.diseases[d].name for d in found if ref.diseases[d].name not in names]
            if last is not None:
                gaps.append(max(0, (when - last).days))
    if not stops:
        return None
    return HcidScreen(
        stops,
        names,
        min(gaps) if gaps else None,
        sorted(set(off_season)),
        cfg.get("source", ""),
        met,
        met_diseases,
    )
