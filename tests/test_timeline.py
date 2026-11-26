"""The travel and incubation timeline: rows, positions and the HTML."""

from __future__ import annotations

import html

from app_helpers import TODAY

from travel_triage.demo import load_brief_scenarios, to_patient
from travel_triage.i18n import Translator
from travel_triage.reference import load_reference
from travel_triage.rules import assess
from travel_triage.timeline import AXIS_MAX_DAYS, axis_pos, timeline_html, timeline_rows

CASES = {c["id"]: c for c in load_brief_scenarios()}
REF = load_reference()


def rows_for(case_id):
    p = to_patient(CASES[case_id], today=TODAY)
    return timeline_rows(p, assess(p, [], REF))


def test_axis_is_logarithmic_from_one_day_to_fifty_years():
    assert axis_pos(1) == 0 and axis_pos(AXIS_MAX_DAYS) == 100
    assert axis_pos(0) == 0 and axis_pos(10**6) == 100  # clamped
    assert axis_pos(7) < axis_pos(21) < axis_pos(365) < axis_pos(4 * 365)


def test_one_row_per_flagged_disease_tier_1_first():
    rows = rows_for("brief_2_thailand_dengue")
    assert rows and [r.tier for r in rows] == sorted(r.tier for r in rows)
    dengue = next(r for r in rows if r.disease_id == "dengue")
    # The stay ended shortly before onset: within the dengue incubation period.
    assert dengue.since_last is not None and dengue.since_last <= dengue.inc_max


def test_years_after_travel_fit_on_the_same_axis():
    strongy = next(r for r in rows_for("brief_4_strongyloides") if r.disease_id == "strongy")
    assert strongy.since_last >= 3 * 365 and strongy.timing == "compatible"
    assert 0 < axis_pos(strongy.since_last) < 100


def test_html_has_every_row_and_the_21_day_line():
    rows = rows_for("brief_3_leishmaniasis")
    out = timeline_html(rows, Translator("en"), html.escape)
    assert out.count("class='tt-tl-row'") == len(rows)
    assert "tt-tl-screen" in out and "21-day travel screen" in out
    assert timeline_html([], Translator("en"), html.escape) == ""
