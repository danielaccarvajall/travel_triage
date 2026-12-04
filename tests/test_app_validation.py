"""Required-field checks behind the "Assess risk" button."""

from __future__ import annotations

from datetime import date

from travel_triage.patient import Patient, Stop, StopKind
from travel_triage.validation import form_problems


def codes(p, **kw):
    kw.setdefault("sex_chosen", True)
    kw.setdefault("prophylaxis_chosen", True)
    return [c for c, _ in form_problems(p, **kw)]


def complete() -> Patient:
    return Patient(
        age=40,
        sex="male",
        symptoms=["fever"],
        onset=date(2026, 11, 20),
        route=[Stop("NG", "Lagos", StopKind.STAY, date(2026, 10, 1), date(2026, 11, 10))],
        transits_asked=True,
        vaccines_asked=True,
        exposures_asked=True,
    )


def test_complete_form_has_no_problems():
    assert codes(complete()) == []


def test_empty_form_lists_everything_in_form_order():
    got = codes(Patient(), sex_chosen=False, prophylaxis_chosen=False)
    assert got == [
        "age",
        "sex",
        "symptoms",
        "onset",
        "route",
        "transits_asked",
        "vaccines_asked",
        "prophylaxis",
        "exposures_asked",
    ]


def test_pregnancy_required_only_for_women_of_childbearing_age():
    p = complete()
    p.sex = "female"
    assert "pregnant" in codes(p)
    p.pregnant = False
    assert "pregnant" not in codes(p)
    p.pregnant, p.age = None, 70
    assert "pregnant" not in codes(p)


def test_route_dates_order_and_transits():
    p = complete()
    p.route.append(Stop("EG", "Cairo", StopKind.TRANSIT, date(2026, 11, 10), None))
    p.route.append(Stop("GB", "London", StopKind.STAY, date(2026, 11, 12), date(2026, 11, 11)))
    problems = dict(form_problems(p, sex_chosen=True, prophylaxis_chosen=True, rows_without_country=1))
    assert problems["route_dates"] == {"places": ["Cairo"]}
    assert problems["route_order"] == {"places": ["London"]}
    assert "left_airport" in problems and problems["route_country"] == {"n": 1}


def test_type_not_chosen_blocks_the_assessment():
    p = complete()
    problems = dict(form_problems(p, sex_chosen=True, prophylaxis_chosen=True, rows_without_kind=["Musanze"]))
    assert problems["route_kind"] == {"places": ["Musanze"]}
    assert codes(p, rows_without_kind=[]) == []
