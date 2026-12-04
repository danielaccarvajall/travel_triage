"""Required-field checks run when the clinician presses "Assess risk".

The risk engine can work with partial data, but a missing onset date or a
missing stopover silently weakens every result. So the form is only assessed
once the fields below are filled. Each problem is a (code, params) pair; the
text comes from the locale files (key "form.err.<code>").
"""

from __future__ import annotations

from collections.abc import Callable

from .patient import Patient, Stop, StopKind

PREGNANCY_AGES = (12, 55)


def form_problems(
    p: Patient,
    *,
    sex_chosen: bool,
    prophylaxis_chosen: bool,
    rows_without_country: int = 0,
    rows_without_kind: list[str] | tuple = (),
    stop_name: Callable[[Stop], str] = lambda s: s.place or s.country_code,
) -> list[tuple[str, dict]]:
    """Everything that blocks the assessment, in the order of the form."""
    out: list[tuple[str, dict]] = []
    if p.age is None:
        out.append(("age", {}))
    if not sex_chosen:
        out.append(("sex", {}))
    if (
        p.sex == "female"
        and p.age is not None
        and PREGNANCY_AGES[0] <= p.age <= PREGNANCY_AGES[1]
        and p.pregnant is None
    ):
        out.append(("pregnant", {}))
    if not p.symptoms:
        out.append(("symptoms", {}))
    if p.onset is None:
        out.append(("onset", {}))

    if rows_without_country:
        out.append(("route_country", {"n": rows_without_country}))
    if not p.route:
        out.append(("route", {}))
    if rows_without_kind:
        # Type has no default: a forgotten transit would otherwise be read as a stay.
        out.append(("route_kind", {"places": list(rows_without_kind)}))
    no_dates = [stop_name(s) for s in p.route if s.arrived is None or s.left is None]
    if no_dates:
        out.append(("route_dates", {"places": no_dates}))
    backwards = [stop_name(s) for s in p.route if s.arrived and s.left and s.left < s.arrived]
    if backwards:
        out.append(("route_order", {"places": backwards}))
    if any(s.kind == StopKind.TRANSIT and s.left_airport is None for s in p.route):
        out.append(("left_airport", {}))
    if not p.transits_asked:
        out.append(("transits_asked", {}))

    if not p.vaccines_asked:
        out.append(("vaccines_asked", {}))
    if not prophylaxis_chosen:
        out.append(("prophylaxis", {}))
    if not p.exposures_asked:
        out.append(("exposures_asked", {}))
    return out
