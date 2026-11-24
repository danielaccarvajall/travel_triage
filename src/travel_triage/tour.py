"""Guided demo: a seven-step walk down the page, for a three-minute presentation.

A man returns from visiting family in Lagos with fever. The demo follows the
page from top to bottom, as a clinician would: the patient, the route (with the
Cairo stopover the form makes sure is asked about), prevention and exposures,
the Assess risk button and its required-field check, the results (a potential
exposure to falciparum malaria, marked "act today"), the map and the clinical
note. The patient is synthetic (the ``nigeria_egypt`` demo case), with dates
relative to today.

Each step says which form values to load, whether the form counts as
submitted, and where the page should scroll. The words live in the locale
files under ``tour.<n>.title`` and ``tour.<n>.body``.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date

from .demo import load_demo_cases, to_patient
from .patient import Patient

TOUR_CASE = "nigeria_egypt"


@dataclass(frozen=True)
class TourStep:
    stage: str  # "first_history": stopover not yet asked; "complete": history complete
    submitted: bool  # True: show the results as if "Assess risk" had been pressed
    show_errors: bool  # True: show the required-field check as if "Assess risk" had been pressed
    anchor: str  # element id the page scrolls to


STEPS = [
    TourStep("complete", submitted=False, show_errors=False, anchor="tt-patient"),
    TourStep("complete", submitted=False, show_errors=False, anchor="tt-travel"),
    TourStep("complete", submitted=False, show_errors=False, anchor="tt-prevention"),
    TourStep("complete", submitted=False, show_errors=False, anchor="tt-assess"),
    TourStep("complete", submitted=True, show_errors=False, anchor="tt-results"),
    TourStep("complete", submitted=True, show_errors=False, anchor="tt-map"),
    TourStep("complete", submitted=True, show_errors=False, anchor="tt-note"),
]


def tour_patient(stage: str, today: date | None = None) -> Patient:
    """The demo patient at a given stage of the story."""
    case = copy.deepcopy(next(c for c in load_demo_cases() if c["id"] == TOUR_CASE))
    p = case["patient"]
    p["exposures_asked"] = True
    cairo = next(s for s in p["route"] if s["place"] == "Cairo")
    if stage == "first_history":
        # The stopover was not mentioned: only Lagos is recorded.
        p["route"] = [s for s in p["route"] if s is not cairo]
        p["transits_asked"] = False
    else:
        cairo["left_airport"] = False  # "a few hours in the airport, never went through passport control"
        p["transits_asked"] = True
    return to_patient(case, today)
