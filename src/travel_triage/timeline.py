"""Travel and incubation timeline for the Travel Triage Card.

One row per flagged disease: its incubation period (from the reference table,
with the timing margin the engine adds), and the patient's possible incubation
for the stay that gave the result: from leaving the place to symptom onset
(shortest) up to arriving there to onset (longest). The axis is logarithmic,
from 1 day to 50 years, so a 5-day dengue and a 4-year Strongyloides exposure
fit on the same chart; a line marks the 21-day travel screen.

Pure data plus an HTML renderer. The chart only shows the numbers the engine
uses for timing. The calendar shows reported dates and marks dates inferred
from neighbouring stops.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from html import escape
from urllib.parse import urlsplit

from babel.dates import format_date
from babel.units import format_unit

from .i18n import cap
from .patient import Patient, Stop, StopKind
from .reference import Disease
from .rules import Assessment, DiseaseAssessment, Level, StopFinding, fill_missing_dates, timing_date_bounds

AXIS_MAX_DAYS = 50 * 365
TICKS = (
    (1, 1, "day"),
    (7, 1, "week"),
    (21, 21, "day"),
    (91, 3, "month"),
    (365, 1, "year"),
    (5 * 365, 5, "year"),
    (AXIS_MAX_DAYS, 50, "year"),
)
SCREEN_DAYS = 21  # the usual "travelled in the last 21 days?" front-door question


@dataclass(frozen=True)
class ExposureWindow:
    stop: str
    since_last: int | None
    since_first: int | None
    timing: str
    single_date: bool
    stop_number: int | None
    level: Level | None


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
    single_date: bool = False
    reference: Disease | None = None
    other_stops: tuple[ExposureWindow, ...] = ()


def _best_finding(d: DiseaseAssessment):
    return next((f for f in d.findings if f.level == d.level), d.findings[0] if d.findings else None)


def _exposure_window(finding: StopFinding | None, route: list[Stop], onset: date | None) -> ExposureWindow:
    valid_index = finding is not None and 0 <= finding.stop_index < len(route)
    stop = route[finding.stop_index] if valid_index else None
    first, last = timing_date_bounds(stop) if stop else (None, None)
    return ExposureWindow(
        stop=finding.stop_label if finding else "",
        since_last=(onset - last).days if onset and last else None,
        since_first=(onset - first).days if onset and first else None,
        timing=finding.timing.value if finding else "unknown",
        single_date=bool(stop and first and not stop.has_dates),
        stop_number=finding.stop_index + 1 if valid_index else None,
        level=finding.level if finding else None,
    )


def timeline_rows(patient: Patient, assessment: Assessment) -> list[TimelineRow]:
    """Rows for every flagged disease, Tier 1 first, then by shortest incubation."""
    rows = []
    route = fill_missing_dates(patient.route)
    for d in assessment.diseases:
        if d.level == Level.NOT_FLAGGED:
            continue
        primary = _best_finding(d)
        window = _exposure_window(primary, route, patient.onset)
        others = tuple(
            _exposure_window(f, route, patient.onset)
            for f in d.findings
            if f is not primary and f.link in {"endemic", "outbreak", "outbreak_far"}
        )
        rows.append(
            TimelineRow(
                disease_id=d.disease.id,
                name=d.disease.name,
                tier=d.tier,
                category=d.category,
                stop=window.stop,
                inc_min=d.disease.incubation_min_days,
                inc_max=d.disease.incubation_max_days,
                margin=assessment.margin_days,
                since_last=window.since_last,
                since_first=window.since_first,
                timing=window.timing,
                single_date=window.single_date,
                reference=d.disease,
                other_stops=others,
            )
        )
    return sorted(rows, key=lambda r: (r.tier, r.inc_min, r.name))


def axis_pos(days: float) -> float:
    """Position of ``days`` on the axis, 0-100 (log scale; under 1 day sits at 0)."""
    days = min(max(days, 1), AXIS_MAX_DAYS)
    return round(100 * math.log10(days) / math.log10(AXIS_MAX_DAYS), 2)


def calendar_html(patient: Patient, t, esc, country_name=str) -> str:
    """Calendar dates in itinerary order, including any inferred endpoints."""

    def date_label(value: date | None, *, inferred: bool = False) -> str:
        if value is None:
            return esc(t("timeline.date_unknown"))
        label = (
            f"<bdi><time datetime='{value.isoformat()}'>{esc(format_date(value, locale=t.lang))}</time></bdi>"
        )
        if inferred:
            label += f" <span class='tt-tl-inferred'>{esc(t('timeline.inferred'))}</span>"
        return label

    route = fill_missing_dates(patient.route)
    stops = []
    for original, effective in zip(patient.route, route, strict=True):
        kind = "route.transit" if original.kind == StopKind.TRANSIT else "route.stay"
        country = country_name(original.country_code)
        place = f"{original.place}, {country}" if original.place and original.place != country else country
        arrived = date_label(effective.arrived, inferred=original.arrived != effective.arrived)
        left = date_label(effective.left, inferred=original.left != effective.left)
        stops.append(
            f"<li><b><bdi>{esc(place)}</bdi></b><span>{esc(cap(t(kind)))}</span>"
            f"<div>{esc(t('route.arrived'))} {arrived}</div><div>{esc(t('route.left'))} {left}</div></li>"
        )
    return (
        f"<div class='tt-tl-calendar'><div class='tt-tl-calendar-head'><b>{esc(t('timeline.calendar'))}</b>"
        f"<span>{esc(t('patient.onset'))} {date_label(patient.onset)}</span></div>"
        f"<ol>{''.join(stops)}</ol></div>"
    )


def _unit(value: float, unit: str, locale: str) -> str:
    return format_unit(value, f"duration-{unit}", length="short", locale=locale)


def _span(days: float, locale: str) -> str:
    if days >= 730:
        return _unit(round(days / 365, 1), "year", locale)
    if days >= 60:
        return _unit(round(days / 30.4), "month", locale)
    return _unit(days, "day", locale)


def _exposure_range(r: TimelineRow | ExposureWindow) -> tuple[int, int] | None:
    """Days from exposure to onset that lie on or before onset, or None if there is no such interval."""
    if r.since_last is None or r.since_first is None or r.since_first < 0:
        return None
    return max(r.since_last, 0), r.since_first


def _exposure_display(r: TimelineRow | ExposureWindow, t) -> tuple[list[str], str]:
    notes = []
    bar = ""
    span = _exposure_range(r)
    if r.since_last is None or r.since_first is None:
        notes.append(t("timeline.no_dates"))
    elif span is None:
        notes.append(t("timeline.onset_before"))
    else:
        # Only the part of the stay on or before onset belongs on this axis.
        lower, upper = span
        a, b = axis_pos(lower), axis_pos(upper)
        bar = f"<span class='tt-tl-exp' style='left:{a}%;width:{max(b - a, 0)}%'></span>"
        if lower == upper:
            notes.append(t("timeline.exposure_one", d=_span(lower, t.lang)))
        else:
            notes.append(t("timeline.possible_interval", a=_span(lower, t.lang), b=_span(upper, t.lang)))
        if r.since_last <= 0 and not r.single_date:
            notes.append(t("timeline.onset_during"))
    if r.single_date:
        notes.append(t("timeline.single_date"))
    return notes, bar


def _overlap_html(r: TimelineRow | ExposureWindow, inc_min: float, inc_max_margin: float) -> str:
    """A band where the exposure interval and the incubation period (with margin) overlap.

    The engine calls the timing compatible exactly when these two intervals overlap,
    so the band shows the reason for "timing fits" on the chart itself.
    """
    span = _exposure_range(r)
    if span is None:
        return ""
    lower, upper = max(span[0], inc_min), min(span[1], inc_max_margin)
    if lower > upper:
        return ""
    a, b = axis_pos(lower), axis_pos(upper)
    return f"<span class='tt-tl-overlap' style='left:{a}%;width:{max(b - a, 0.6)}%'></span>"


def _verdict_html(timing: str, t, esc) -> str:
    kind = timing if timing in ("compatible", "too_early", "too_late") else "unknown"
    return f"<span class='tt-tl-verdict {kind}'>{esc(t('timeline.verdict_' + kind))}</span>"


def _track_html(screen: float, reference_track: str, exposure_bar: str, overlap: str = "") -> str:
    return (
        f"<div class='tt-tl-track' aria-hidden='true'>{overlap}"
        f"<span class='tt-tl-screen' style='left:{screen}%'></span>{reference_track}{exposure_bar}</div>"
    )


def _references_html(disease: Disease | None, t, esc) -> str:
    if disease is None:
        return ""
    items = []
    typical = t.disease_field(disease, "incubation_typical").strip()
    if typical:
        # Quantitative entries in the reference column use days. Qualitative entries
        # can describe longer periods in words, such as "weeks to months".
        in_days = re.match(r"(?:usually within )?[0-9]", disease.incubation_typical.strip())
        key = "timeline.typical_days" if in_days else "timeline.typical"
        items.append(f"<span>{esc(t(key, value=typical))}</span>")
    links = []
    for name, url in (("CDC", disease.source_cdc), ("WHO", disease.source_who)):
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme in ("http", "https") and parsed.netloc:
            links.append(
                f"<a href='{escape(url, quote=True)}' target='_blank' rel='noopener noreferrer'>{name}</a>"
            )
    if links:
        items.append(f"<span>{esc(t('assess.references'))} {' '.join(links)}</span>")
    if disease.provisional:
        items.append(f"<span>{esc(t('assess.provisional_short'))}</span>")
    return f"<div class='tt-tl-ref'>{''.join(items)}</div>" if items else ""


def _other_stops_html(
    windows: tuple[ExposureWindow, ...], screen: float, track: str, row: TimelineRow, t, esc
) -> str:
    if not windows:
        return ""
    rows = []
    for window in windows:
        notes, bar = _exposure_display(window, t)
        label = esc(window.stop)
        if window.stop_number is not None:
            label = f"<bdi>{window.stop_number}</bdi> · {label}"
        if window.level == Level.NOT_FLAGGED:
            notes.append(t("level.not_flagged"))
        description = " · ".join(notes)
        overlap = _overlap_html(window, row.inc_min, row.inc_max + row.margin)
        rows.append(
            f"<li><b><bdi>{label}</bdi></b> {_verdict_html(window.timing, t, esc)}<div>{esc(description)}</div>"
            f"{_track_html(screen, track, bar, overlap)}</li>"
        )
    return (
        f"<details class='tt-tl-other'><summary>{esc(t('timeline.other_stops', n=len(windows)))}</summary>"
        f"<ul>{''.join(rows)}</ul></details>"
    )


def _legend_html(margin: int, t, esc) -> str:
    keys = (
        ("exp", t("timeline.key_exp")),
        ("inc", t("timeline.key_inc")),
        ("margin", t("timeline.key_margin", n=margin)),
        ("overlap", t("timeline.key_overlap")),
        ("screen", t("timeline.key_screen")),
    )
    items = "".join(f"<span><i class='tt-tl-key {k}'></i>{esc(label)}</span>" for k, label in keys)
    return f"<div class='tt-tl-legend'>{items}</div>"


def timeline_html(rows: list[TimelineRow], t, esc) -> str:
    """The chart as HTML (percent positions, so it fits any column width).

    Each row reads in three steps: a verdict chip (does the timing fit?), two labelled
    facts in the same colours as the bars (exposure to onset, incubation period), and
    the bars themselves on two lanes with the overlap shaded. The legend sits above the
    rows so the colours are explained before they are used.
    """
    if not rows:
        return ""
    screen = axis_pos(SCREEN_DAYS)
    ticks = "".join(
        f"<span class='tt-tl-tick' style='left:{axis_pos(d)}%'>{esc(_unit(value, unit, t.lang))}</span>"
        for d, value, unit in TICKS
    )
    body = []
    for r in rows:
        lo, hi = axis_pos(r.inc_min), axis_pos(r.inc_max)
        hi_m = axis_pos(r.inc_max + r.margin)
        track = (
            f"<span class='tt-tl-inc' style='left:{lo}%;width:{max(hi - lo, 0.8)}%'></span>"
            f"<span class='tt-tl-margin' style='left:{hi}%;width:{max(hi_m - hi, 0)}%'></span>"
        )
        notes, bar = _exposure_display(r, t)
        overlap = _overlap_html(r, r.inc_min, r.inc_max + r.margin)
        exposure = " · ".join(filter(None, [*notes, r.stop]))
        inc = t("timeline.incubation_range", a=_span(r.inc_min, t.lang), b=_span(r.inc_max, t.lang))
        body.append(
            f"<div class='tt-tl-row'><div class='tt-tl-label'><span class='tt-tl-tier'>T{r.tier}</span>"
            f"<span class='tt-tl-name'>{esc(t.disease(r.disease_id, r.name))}</span>"
            f"{_verdict_html(r.timing, t, esc)}</div>"
            f"<div class='tt-tl-facts'>"
            f"<span class='tt-tl-fact'><i class='tt-tl-key exp'></i><b>{esc(t('timeline.fact_exp'))}</b>"
            f" <span class='tt-tl-sub'>{esc(exposure)}</span></span>"
            f"<span class='tt-tl-fact'><i class='tt-tl-key inc'></i><b>{esc(t('timeline.fact_inc'))}</b>"
            f" <span class='tt-tl-sub'>{esc(inc)}</span></span></div>"
            f"{_track_html(screen, track, bar, overlap)}{_references_html(r.reference, t, esc)}"
            f"{_other_stops_html(r.other_stops, screen, track, r, t, esc)}</div>"
        )
    return (
        "<div class='tt-tl'>"
        + _legend_html(rows[0].margin, t, esc)
        + f"<div class='tt-tl-row tt-tl-axis'><div class='tt-tl-label'></div><div class='tt-tl-scale'>{ticks}</div></div>"
        + "".join(body)
        + "</div>"
    )
