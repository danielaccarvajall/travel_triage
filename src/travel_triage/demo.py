"""Synthetic demo patients (config/demo_cases.json).

Dates are stored as "days before the assessment", so the demos keep lining
up with the alert database as it refreshes every 6 hours.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from .fhir import load_record
from .patient import Patient, Stop, StopKind
from .reference import CONFIG_DIR

DEMO_FILE = CONFIG_DIR / "demo_cases.json"
# The hackathon brief's four scenarios and negative control (with what each should show).
BRIEF_FILE = CONFIG_DIR / "brief_scenarios.json"


def load_demo_cases(path: Path = DEMO_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def load_brief_scenarios(path: Path = BRIEF_FILE) -> list[dict]:
    return load_demo_cases(path)


def _ago(days, today: date) -> date | None:
    return None if days is None else today - timedelta(days=days)


def to_patient(case: dict, today: date | None = None) -> Patient:
    today = today or date.today()
    p = case["patient"]
    route = [
        Stop(
            country_code=s["country"],
            place=s.get("place", ""),
            kind=StopKind(s.get("kind", "stay")),
            arrived=_ago(s.get("arrived_days_ago"), today),
            left=_ago(s.get("left_days_ago"), today),
            left_airport=s.get("left_airport"),
        )
        for s in p["route"]
    ]
    return Patient(
        age=p.get("age"),
        sex=p.get("sex", "unknown"),
        pregnant=p.get("pregnant"),
        medical_history=p.get("medical_history", ""),
        symptoms=list(p.get("symptoms", [])),
        other_symptoms=p.get("other_symptoms", ""),
        onset=_ago(p.get("onset_days_ago"), today),
        route=route,
        transits_asked=p.get("transits_asked", False),
        vaccines=list(p.get("vaccines", [])),
        vaccines_asked=p.get("vaccines_asked", False),
        malaria_prophylaxis=p.get("malaria_prophylaxis", "unknown"),
        exposures=list(p.get("exposures", [])),
        exposures_asked=p.get("exposures_asked", False),
        seen_on=today,
        record=load_record(case.get("gp_record", ""), today),
    )
