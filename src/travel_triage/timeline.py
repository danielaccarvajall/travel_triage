"""Travel and incubation timeline for the Travel Triage Card.

One row per flagged disease: its incubation period (from the reference table,
with the timing margin the engine adds), and the patient's possible incubation
for the stay that gave the result: from leaving the place to symptom onset
(shortest) up to arriving there to onset (longest). The axis is logarithmic,
from 1 day to 50 years, so a 5-day dengue and a 4-year Strongyloides exposure
fit on the same chart; a line marks the 21-day travel screen.

Pure data plus an HTML renderer. The chart only shows the numbers the engine
already used (``rules.check_timing``); it adds no rule of its own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .patient import Patient
from .rules import Assessment, DiseaseAssessment, Level

AXIS_MAX_DAYS = 50 * 365
TICKS = (
    (1, "1 d"),
    (7, "1 wk"),
    (21, "21 d"),
    (91, "3 mo"),
    (365, "1 y"),
    (5 * 365, "5 y"),
    (AXIS_MAX_DAYS, "50 y"),
)
SCREEN_DAYS = 21  # the usual "travelled in the last 21 days?" front-door question


@dataclass(frozen=True)
class TimelineRow:
    disease_id: str
    name: str
    tier: int
    category: str
    stop: str
    inc_min: float
    inc_max: float
    margin: int
    since_last: int | None  # days from leaving the place to onset (shortest possible incubation)
    since_first: int | None  # days from arriving there to onset (longest possible incubation)
    timing: str  # compatible / too_early / too_late / unknown


def _best_finding(d: DiseaseAssessment):
    return next((f for f in d.findings if f.level == d.level), d.findings[0] if d.findings else None)


def timeline_rows(patient: Patient, assessment: Assessment) -> list[TimelineRow]:
    """Rows for every flagged disease, Tier 1 first, then by shortest incubation."""
    rows = []
    for d in assessment.diseases:
        if d.level == Level.NOT_FLAGGED:
            continue
        f = _best_finding(d)
        stop = patient.route[f.stop_index] if f and f.stop_index < len(patient.route) else None
        first = stop and (stop.arrived or stop.left)
        last = stop and (stop.left or stop.arrived)
        onset = patient.onset
        rows.append(
            TimelineRow(
                d.disease.id,
                d.disease.name,
                d.tier,
                d.category,
                f.stop_label if f else "",
                d.disease.incubation_min_days,
                d.disease.incubation_max_days,
                assessment.margin_days,
                (onset - last).days if onset and last else None,
                (onset - first).days if onset and first else None,
                f.timing.value if f else "unknown",
            )
        )
    return sorted(rows, key=lambda r: (r.tier, r.inc_min, r.name))


def axis_pos(days: float) -> float:
    """Position of ``days`` on the axis, 0-100 (log scale; under 1 day sits at 0)."""
    days = min(max(days, 1), AXIS_MAX_DAYS)
    return round(100 * math.log10(days) / math.log10(AXIS_MAX_DAYS), 2)


def _span(days: int) -> str:
    if days >= 730:
        return f"{days / 365:.1f} y".replace(".0 ", " ")
    if days >= 60:
        return f"{round(days / 30.4)} mo"
    return f"{days} d"


def timeline_html(rows: list[TimelineRow], t, esc) -> str:
    """The chart as HTML (percent positions, so it fits any column width)."""
    if not rows:
        return ""
    screen = axis_pos(SCREEN_DAYS)
    ticks = "".join(
        f"<span class='tt-tl-tick' style='left:{axis_pos(d)}%'>{esc(label)}</span>" for d, label in TICKS
    )
    body = []
    for r in rows:
        lo, hi = axis_pos(r.inc_min), axis_pos(r.inc_max)
        hi_m = axis_pos(r.inc_max + r.margin)
        track = (
            f"<span class='tt-tl-inc' style='left:{lo}%;width:{max(hi - lo, 0.8)}%'></span>"
            f"<span class='tt-tl-margin' style='left:{hi}%;width:{max(hi_m - hi, 0)}%'></span>"
        )
        if r.since_last is not None and r.since_first is not None:
            a, b = axis_pos(max(r.since_last, 1)), axis_pos(max(r.since_first, 1))
            track += f"<span class='tt-tl-exp' style='left:{a}%;width:{max(b - a, 0.6)}%'></span>"
            if r.since_last == r.since_first or r.since_last < 1:
                when = t("timeline.exposure_one", d=_span(max(r.since_first, 0)))
            else:
                when = t("timeline.exposure", a=_span(max(r.since_last, 0)), b=_span(r.since_first))
        else:
            when = t("timeline.no_dates")
        inc = t(
            "timeline.incubation",
            a=_span(int(r.inc_min)) if r.inc_min >= 1 else f"{r.inc_min:g} d",
            b=_span(int(r.inc_max)),
        )
        body.append(
            f"<div class='tt-tl-row'><div class='tt-tl-label'><span class='tt-tl-tier'>T{r.tier}</span>"
            f"<span class='tt-tl-name'>{esc(t.disease(r.disease_id, r.name))}</span>"
            f"<span class='tt-tl-sub'>{esc(r.stop)} · {esc(when)} · {esc(inc)} · "
            f"{esc(t('timing.' + r.timing))}</span></div>"
            f"<div class='tt-tl-track'><span class='tt-tl-screen' style='left:{screen}%'></span>{track}</div></div>"
        )
    legend = (
        f"<div class='tt-tl-legend'><span><i class='tt-tl-key inc'></i>{esc(t('timeline.key_inc'))}</span>"
        f"<span><i class='tt-tl-key margin'></i>{esc(t('timeline.key_margin', n=rows[0].margin))}</span>"
        f"<span><i class='tt-tl-key exp'></i>{esc(t('timeline.key_exp'))}</span>"
        f"<span><i class='tt-tl-key screen'></i>{esc(t('timeline.key_screen'))}</span></div>"
    )
    return (
        "<div class='tt-tl'>"
        f"<div class='tt-tl-row tt-tl-axis'><div class='tt-tl-label'></div><div class='tt-tl-scale'>{ticks}</div></div>"
        + "".join(body)
        + legend
        + "</div>"
    )
