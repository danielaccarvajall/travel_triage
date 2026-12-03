"""Follow-up prompts: information the clinician may have missed.

These are rules over the *patient record* (and the engine's result), not
over the alerts. Each prompt is a ``FollowUp`` whose text lives in
locales/*.json, so it can be translated.

The most common gap in travel histories is the stopover: a UK patient back
from Nigeria may have changed planes in Cairo or Addis Ababa, or spent a
night there. So unless the clinician ticks "asked about stopovers", the
first prompt is always to ask.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from .patient import Patient, StopKind
from .reference import Reference
from .rules import Assessment, Level

PREGNANCY_RELEVANT = {"zika", "hev", "oropouche", "malaria_pf", "malaria_pv", "lassa", "yellow_fever"}


@dataclass(frozen=True)
class FollowUp:
    code: str
    priority: str  # "urgent", "important", "routine"
    params: dict = field(default_factory=dict, hash=False)

    @property
    def rank(self) -> int:
        return {"urgent": 0, "important": 1, "routine": 2}[self.priority]


def follow_ups(
    patient: Patient, assessment: Assessment, ref: Reference, country_name=lambda c: c
) -> list[FollowUp]:
    out: list[FollowUp] = []
    route = patient.route
    label = lambda s: s.place or country_name(s.country_code)  # noqa: E731
    active = [d for d in assessment.diseases if d.level != Level.NOT_FLAGGED]
    active_ids = {d.disease.id for d in active}

    # -- viral haemorrhagic fever screen (UKHSA/ACDP) ---------------------------
    # Always first, whatever the season: the questions are what reveal the exposure.
    hs = assessment.hcid_screen
    if hs is not None:
        params = {
            "stops": ", ".join(hs.stops),
            "diseases": ", ".join(hs.diseases),
            "window": ref.settings.get("hcid_screen", {}).get("window_days", 21),
        }
        if hs.isolate_now:
            # The record already meets a possible-VHF criterion: act, do not ask again.
            out.append(FollowUp("hcid_isolate", "urgent", {**params, "criteria": list(hs.met)}))
        elif hs.off_season:
            out.append(
                FollowUp(
                    "hcid_screen_off_season", "urgent", {**params, "off_season": ", ".join(hs.off_season)}
                )
            )
        else:
            out.append(FollowUp("hcid_screen", "urgent", params))

    # -- route --------------------------------------------------------------
    if not route:
        out.append(FollowUp("ask_route", "urgent"))
    if not patient.transits_asked:
        out.append(FollowUp("ask_transits", "urgent"))
    for s in route:
        if s.kind == StopKind.TRANSIT and s.left_airport is None:
            out.append(FollowUp("ask_left_airport", "important", {"stop": label(s)}))
        if s.arrived is None or s.left is None:
            out.append(FollowUp("ask_stop_dates", "important", {"stop": label(s)}))
        elif s.left < s.arrived:
            out.append(FollowUp("check_stop_dates", "important", {"stop": label(s)}))
        if s.place and not s.place_found:
            out.append(
                FollowUp(
                    "place_not_found", "routine", {"stop": s.place, "country": country_name(s.country_code)}
                )
            )
    for a, b in itertools.pairwise(route):
        if a.left and b.arrived and (b.arrived - a.left).days > 1:
            out.append(
                FollowUp(
                    "ask_gap",
                    "important",
                    {"a": label(a), "b": label(b), "from": a.left.isoformat(), "to": b.arrived.isoformat()},
                )
            )

    # -- symptoms and timing -------------------------------------------------
    if patient.onset is None:
        out.append(FollowUp("ask_onset", "urgent"))
    if not patient.symptoms:
        out.append(FollowUp("ask_symptoms", "important"))
    last_left = max((s.left for s in route if s.left), default=None)
    if patient.onset and last_left and patient.onset < last_left:
        out.append(FollowUp("onset_during_trip", "routine"))

    # -- vaccines, prophylaxis, exposures ---------------------------------------
    # Vaccines for the possible diseases and for anything endemic on the route
    # (a yellow fever certificate matters even before symptoms point to it).
    route_countries = {s.country_code for s in route}
    endemic_ids = {did for did, area in ref.endemic.items() if area.countries & route_countries}
    relevant_vaccines = sorted({v.label for did in active_ids | endemic_ids for v in ref.vaccines_for(did)})
    if not patient.vaccines_asked and relevant_vaccines:
        out.append(FollowUp("ask_vaccines", "important", {"vaccines": relevant_vaccines}))
    if active_ids & {"malaria_pf", "malaria_pv"} and patient.malaria_prophylaxis == "unknown":
        out.append(FollowUp("ask_prophylaxis", "urgent"))
    relevant_exposures = sorted(
        {e for d in active for e in ref.exposures_for(d.disease.id)} - set(patient.exposures)
    )
    if not patient.exposures_asked and relevant_exposures:
        out.append(FollowUp("ask_exposures", "important", {"exposures": relevant_exposures}))

    # -- inpatient stay abroad (UKHSA CPE screening) ----------------------------------
    # Asked of any traveller back within 12 months: a yes leads to the CPE check.
    recent = any(s.left is None or 0 <= (patient.seen_on - s.left).days <= 365 for s in route)
    if route and recent and not patient.exposures_asked and "hospital_abroad" not in patient.exposures:
        out.append(FollowUp("ask_hospital_abroad", "important"))

    # -- pregnancy ----------------------------------------------------------------
    of_age = patient.age is None or 12 <= patient.age <= 55
    if patient.sex == "female" and of_age and patient.pregnant is None and active_ids & PREGNANCY_RELEVANT:
        out.append(
            FollowUp(
                "ask_pregnancy",
                "important",
                {"diseases": sorted(ref.diseases[d].name for d in active_ids & PREGNANCY_RELEVANT)},
            )
        )

    # -- older travel ----------------------------------------------------------------
    out.append(FollowUp("ask_older_travel", "routine"))

    # -- nothing travel-related ---------------------------------------------------------
    if route and patient.onset and not any(d.level == Level.HIGH for d in assessment.diseases):
        out.append(FollowUp("consider_non_travel", "routine"))

    out.sort(key=lambda f: f.rank)
    return out
