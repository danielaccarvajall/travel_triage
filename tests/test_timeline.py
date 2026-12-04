"""The travel and incubation timeline: rows, positions and the HTML."""

from __future__ import annotations

import html
import re
from dataclasses import replace

from app_helpers import TODAY, ago, patient, stop

from travel_triage.demo import load_brief_scenarios, to_patient
from travel_triage.i18n import Translator
from travel_triage.patient import StopKind
from travel_triage.reference import load_reference
from travel_triage.rules import assess
from travel_triage.timeline import AXIS_MAX_DAYS, axis_pos, calendar_html, timeline_html, timeline_rows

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


def test_timeline_uses_the_engines_inferred_departure_without_changing_the_entered_date():
    p = patient(
        [stop("TH", 10, None, "<Bangkok>"), stop("GB", 5, 5, kind=StopKind.TRANSIT)],
        symptoms=("fever", "rash", "arthralgia"),
    )
    assessment = assess(p, [], REF)
    dengue = next(row for row in timeline_rows(p, assessment) if row.disease_id == "dengue")
    assert (dengue.since_last, dengue.since_first) == (2, 7)
    assert (dengue.timing, dengue.single_date) == ("compatible", False)
    assert p.route[0].left is None

    calendar = calendar_html(p, Translator("en"), html.escape)
    assert "Inferred from a neighbouring stop" in calendar
    assert ago(5).isoformat() in calendar and ago(3).isoformat() in calendar
    assert "&lt;Bangkok&gt;" in calendar and "<span>Transit</span>" in calendar


def test_onset_during_a_stay_shows_the_pre_onset_interval():
    p = patient([stop("TH", 8, 1)], symptoms=("fever", "rash", "arthralgia"))
    row = next(row for row in timeline_rows(p, assess(p, [], REF)) if row.disease_id == "dengue")
    assert (row.since_last, row.since_first) == (-2, 5)
    out = timeline_html([row], Translator("en"), html.escape)
    assert "Onset date falls within this stop" in out
    assert "0 days to 5 days before onset" in out
    assert "class='tt-tl-exp' style='left:0.0%" in out


def test_onset_before_a_stop_has_no_exposure_bar():
    row = replace(rows_for("brief_2_thailand_dengue")[0], since_last=-5, since_first=-1)
    out = timeline_html([row], Translator("en"), html.escape)
    assert "Onset was before this stop" in out
    assert "class='tt-tl-exp'" not in out


def test_single_date_fallback_and_localized_calendar():
    p = patient([stop("TH", 8, None)], symptoms=("fever", "rash", "arthralgia"))
    row = next(row for row in timeline_rows(p, assess(p, [], REF)) if row.disease_id == "dengue")
    assert (row.since_last, row.since_first, row.single_date) == (5, 5, True)
    out = timeline_html([row], Translator("en"), html.escape)
    assert "Timing uses the only available stop date" in out
    assert "Onset date falls within this stop" not in out
    calendar = calendar_html(p, Translator("fr"), html.escape)
    assert "Dates du voyage" in calendar and "Inconnue" in calendar


def test_each_linked_stop_gets_a_column_with_its_own_verdict():
    p = patient(
        [
            stop("TH", 45, 40, "Earlier stay"),
            stop("TH", 10, 6, "Main stay"),
            stop("TH", 6, 4, "Later stay"),
            stop("GB", 1, 1, "Unrelated stop"),
        ],
        symptoms=("fever", "rash", "arthralgia"),
    )
    dengue = next(row for row in timeline_rows(p, assess(p, [], REF)) if row.disease_id == "dengue")
    assert dengue.stop == "Main stay"
    assert [(w.stop_number, w.timing) for w in dengue.other_stops] == [(1, "too_late"), (3, "compatible")]

    rendered = timeline_html([dengue], Translator("en"), html.escape)
    assert rendered.count("class='tt-tl-row'") == 1
    assert "<details" not in rendered  # nothing folded away
    # One column per linked stop, in route order, with its exposure interval stated once.
    heads = re.findall(
        r"<div class='tt-tl-cell head'><span><i class='tt-tl-key exp'></i><b>(.*?)</b>", rendered
    )
    assert heads == ["<bdi>1</bdi> · Earlier stay", "<bdi>2</bdi> · Main stay", "<bdi>3</bdi> · Later stay"]
    assert "Earlier stay" in rendered and "Later stay" in rendered
    assert "No match found" in rendered
    assert "Unrelated stop" not in rendered
    # A verdict per stop; the stop the bars show is outlined; one chart track for the row.
    assert rendered.count("class='tt-tl-track'") == 1
    assert (
        "class='tt-tl-verdict too_late'" in rendered
        and rendered.count("class='tt-tl-verdict compatible'") == 2
    )
    assert rendered.count("class='tt-tl-cell shown'") == 1


def test_timeline_shows_typical_period_and_reference_links_where_available():
    dengue = next(r for r in rows_for("brief_2_thailand_dengue") if r.disease_id == "dengue")
    rendered = timeline_html([dengue], Translator("en"), html.escape)
    assert "Typical incubation (days): 5-7" in rendered
    assert REF.diseases["dengue"].source_cdc in rendered
    assert REF.diseases["dengue"].source_who in rendered
    assert "<details" not in rendered

    strongy = next(r for r in rows_for("brief_4_strongyloides") if r.disease_id == "strongy")
    rendered = timeline_html([strongy], Translator("en"), html.escape)
    assert "Typical incubation: years" in rendered
    assert "Typical incubation (days)" not in rendered


def test_each_row_states_the_verdict_and_both_intervals_in_words():
    dengue = next(r for r in rows_for("brief_2_thailand_dengue") if r.disease_id == "dengue")
    out = timeline_html([dengue], Translator("en"), html.escape)
    assert "class='tt-tl-verdict compatible'>Timing fits<" in out
    assert (
        "<b class='tt-tl-fact-label'>Patient&#x27;s possible exposure:</b>" in out and "before onset" in out
    )
    assert "<b class='tt-tl-fact-label'>Disease incubation (reference):</b>" in out
    # The header row names the columns once, for the wide layout.
    assert "<b>Patient&#x27;s possible exposure</b>" in out and "<b>Disease incubation (reference)</b>" in out
    # The legend is read before the rows.
    assert out.index("tt-tl-legend") < out.index("class='tt-tl-row'")


def test_overlap_band_appears_only_when_the_timing_fits():
    dengue = next(r for r in rows_for("brief_2_thailand_dengue") if r.disease_id == "dengue")
    assert dengue.timing == "compatible"
    assert "class='tt-tl-overlap'" in timeline_html([dengue], Translator("en"), html.escape)

    too_late = replace(dengue, since_last=200, since_first=220, timing="too_late")
    out = timeline_html([too_late], Translator("en"), html.escape)
    assert "class='tt-tl-overlap'" not in out
    assert "class='tt-tl-verdict too_late'>Longer ago than incubation<" in out

    too_early = replace(dengue, since_last=0, since_first=1, timing="too_early")
    out = timeline_html([too_early], Translator("en"), html.escape)
    assert "class='tt-tl-overlap'" not in out
    assert "Too soon for incubation" in out


def test_overlap_band_matches_the_engine_for_every_brief_scenario():
    for case_id in CASES:
        for row in rows_for(case_id):
            rendered = timeline_html([replace(row, other_stops=())], Translator("en"), html.escape)
            has_band = "class='tt-tl-overlap'" in rendered
            assert has_band == (row.timing == "compatible"), (case_id, row.disease_id)


def test_rows_are_grouped_by_tier_with_a_count():
    rows = rows_for("brief_1_lagos_vfr")
    out = timeline_html(rows, Translator("en"), html.escape)
    tiers = sorted({r.tier for r in rows})
    for n in tiers:
        count = sum(r.tier == n for r in rows)
        assert f"<div class='tt-tl-group tier{n}'>Tier {n} · " in out
        assert f"<span class='tt-tl-group-n'>{count}</span>" in out
    # Groups follow the tier order, and every row appears once.
    positions = [out.index(f"tt-tl-group tier{n}'") for n in tiers]
    assert positions == sorted(positions)
    assert out.count("class='tt-tl-row'") == len(rows)


def test_stops_a_disease_is_not_linked_to_show_a_dash_in_the_shared_columns():
    rows = rows_for("brief_1_lagos_vfr")
    out = timeline_html(rows, Translator("en"), html.escape)
    n_stops = int(re.search(r"--tt-stops:(\d+)", out).group(1))
    assert len(re.findall(r"class='tt-tl-cell(?: [a-z]+)?'", out)) == n_stops * (
        len(rows) + 1
    )  # every row plus the header
