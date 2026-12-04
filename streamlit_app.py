"""Travel Triage: the clinician web app (Streamlit).

Run locally:   streamlit run streamlit_app.py

One page, top to bottom, in the order of a consultation: the clinician fills
in patient, travel, prevention and exposures, then presses "Assess risk".
Required fields are checked first (src/travel_triage/validation.py); only a
complete form is assessed, and then the questions still to ask, the results
and the map appear below. This file only draws the interface. The logic lives in src/travel_triage/
(risk engine, follow-up prompts, map) and is tested without Streamlit.

Privacy: everything typed here lives in the Streamlit session (server
memory) for as long as the browser tab is open. Nothing is written to disk,
logged, or sent to another service.
"""

from __future__ import annotations

import hashlib
import html
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from babel.dates import format_date
from streamlit_searchbox import st_searchbox

sys.path.insert(0, str(Path(__file__).parent / "src"))

from outbreak_collector.config import load_settings  # noqa: E402
from outbreak_collector.enrich.diseases import DiseaseMatcher  # noqa: E402
from outbreak_collector.health import check_health  # noqa: E402
from travel_triage import (
    freetext,  # noqa: E402
    route_table,  # noqa: E402
)
from travel_triage.alerts import load_alerts  # noqa: E402
from travel_triage.demo import load_brief_scenarios, load_demo_cases, to_patient  # noqa: E402
from travel_triage.fhir import load_record  # noqa: E402
from travel_triage.followup import follow_ups  # noqa: E402
from travel_triage.grids import LAYERS_FILE  # noqa: E402
from travel_triage.i18n import Translator, available_languages, cap  # noqa: E402
from travel_triage.intelligence_view import render_intelligence  # noqa: E402
from travel_triage.mapview import (  # noqa: E402
    AUTHORITY_COLOURS,
    STAY_COLOUR,
    TRANSIT_COLOUR,
    build_map,
    build_world_map,
    filter_alerts,
)
from travel_triage.patient import Patient, Stop, StopKind  # noqa: E402
from travel_triage.places import PlaceOption, default_gazetteer, key  # noqa: E402
from travel_triage.reference import CONFIG_DIR, default_reference  # noqa: E402
from travel_triage.report import (  # noqa: E402
    audit_text,
    build_note,
    free_text_label,
    free_text_parts,
    to_pdf,
    to_text,
)
from travel_triage.route_table import as_date, empty_route, table_from_stops  # noqa: E402
from travel_triage.rules import (  # noqa: E402
    AUTHORITY_RANK,
    DiseaseAssessment,
    Level,
    alert_window,
    assess,
    evidence_block,
)
from travel_triage.sciname import italic_html, italic_md  # noqa: E402
from travel_triage.signals import load_signals  # noqa: E402
from travel_triage.surveillance import reports_csv  # noqa: E402
from travel_triage.timeline import calendar_html, timeline_html, timeline_rows  # noqa: E402
from travel_triage.tour import STEPS as TOUR_STEPS  # noqa: E402
from travel_triage.tour import tour_patient
from travel_triage.validation import form_problems  # noqa: E402
from travel_triage.version import code_version, refresh_if_changed  # noqa: E402

# Brand images (logo by the team): full logo, picture only, header lockup and favicon.
BRAND = Path(__file__).parent / "static" / "img" / "brand"
st.set_page_config(page_title="Travel Triage", page_icon=str(BRAND / "favicon.png"), layout="wide")


def brand_url(name: str) -> str:
    """URL of a brand image, with a short hash of its content so browsers fetch it again
    whenever the image file changes (same file name, new picture)."""
    path = BRAND / name
    version = hashlib.sha1(path.read_bytes()).hexdigest()[:8] if path.exists() else "0"
    return f"app/static/img/brand/{name}?v={version}"


ASSETS = Path(__file__).parent / "assets"
# Illustrations: openly licensed files in static/img/art, credited in the footer once added.
# Each one is optional: without the file the page keeps its drawn artwork.
ART = Path(__file__).parent / "static" / "img" / "art"


def art_url(name: str) -> str | None:
    return f"app/static/img/art/{name}.svg" if (ART / f"{name}.svg").exists() else None


CSS = (ASSETS / "style.css").read_text(encoding="utf-8")
# Line icons from Tabler Icons (MIT licence, assets/icons/LICENSE-tabler.txt), inlined as SVG.
ICONS = {p.stem: p.read_text(encoding="utf-8") for p in (ASSETS / "icons").glob("*.svg")}


def icon(name: str) -> str:
    return f"<span class='tt-i'>{ICONS.get(name, '')}</span>"


# --------------------------------------------------------------------------
# cached data (shared by all sessions; contains no patient data)
# --------------------------------------------------------------------------


@st.cache_resource
def reference():
    return default_reference()


@st.cache_resource
def gazetteer():
    return default_gazetteer()


@st.cache_resource
def disease_matcher():
    return DiseaseMatcher.from_files(
        CONFIG_DIR / "disease_reference.csv", CONFIG_DIR / "disease_aliases.toml"
    )


@st.cache_data(ttl=900, show_spinner=False)
def alerts_and_status():
    """Outbreak alerts and source status, and whether the database could be read.

    A missing, empty or unreadable database must not take the page down: the
    assessment still runs on the endemic reference, and a banner says so.
    """
    try:
        alerts, statuses = load_alerts(load_settings().database_url)
    except Exception:
        return [], [], False
    return alerts, statuses, True


@st.cache_data(ttl=900, show_spinner=False)
def data_health():
    """Freshness of the outbreak data (reads only the collector's run log). None if unknown."""
    try:
        return check_health(load_settings().database_url)
    except Exception:  # a missing or older database must never break the page
        return None


@st.cache_resource
def cache_state() -> dict:
    """Which version of the code and data the cached objects above were built from."""
    return {}


# A redeploy can keep the server process, and with it the cached objects built by
# the previous code. Rebuild them whenever the code or data changed
# (see src/travel_triage/version.py).
refresh_if_changed(
    cache_state(),
    code_version(),
    [reference, gazetteer, disease_matcher, alerts_and_status, data_health],
)
ref, gaz = reference(), gazetteer()
alerts, statuses, alerts_ok = alerts_and_status()
health = data_health()
SHORT_SOURCE = {"who_don": "WHO", "cdc_notices": "CDC", "ecdc": "ECDC", "fcdo": "UK FCDO", "ukhsa": "UKHSA"}


# --------------------------------------------------------------------------
# session state: the form
# --------------------------------------------------------------------------

DEFAULTS = dict(
    age=None,
    sex=None,
    pregnant=None,
    history="",
    symptoms=[],
    other_symptoms="",
    onset=None,
    transits_asked=False,
    vaccines=[],
    vaccines_asked=False,
    prophylaxis=None,
    exposures=[],
    exposures_asked=False,
)


def init_state() -> None:
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v)
    st.session_state.setdefault("route_df", empty_route())
    st.session_state.setdefault("route_version", 0)
    st.session_state.setdefault("seen_on", date.today())
    st.session_state.setdefault("gp_record", None)  # id of the linked synthetic GP record (data/fhir)
    st.session_state.setdefault("submitted", None)  # the Patient last assessed
    # Free-text findings (freetext.Finding.key) the clinician added, or chose to keep as text only.
    st.session_state.setdefault("ft_added", set())
    st.session_state.setdefault("ft_kept", set())
    st.session_state.setdefault("problems", [])
    st.session_state.setdefault("editing", False)  # form shown again over the results ("Edit")
    st.session_state.setdefault("demo_group", "showcase")  # which demo patients the picker lists
    st.session_state.setdefault("tour_step", None)  # guided demo: current step, or None
    st.session_state.setdefault("scroll_to", None)
    st.session_state.setdefault("view", "overview")  # the surveillance overview is the home page


def load_patient_into_form(p: Patient) -> None:
    st.session_state.update(
        age=p.age,
        sex=p.sex,
        pregnant=p.pregnant,
        history=p.medical_history,
        symptoms=p.symptoms,
        other_symptoms=p.other_symptoms,
        onset=p.onset,
        transits_asked=p.transits_asked,
        vaccines=p.vaccines,
        vaccines_asked=p.vaccines_asked,
        prophylaxis=p.malaria_prophylaxis,
        exposures=p.exposures,
        exposures_asked=p.exposures_asked,
        seen_on=p.seen_on,
        gp_record=p.record.id.removesuffix("-gp-record") if p.record else None,
    )
    st.session_state.route_df = table_from_stops(p.route)
    st.session_state.route_version += 1  # forces the table widget to reload
    st.session_state.submitted = None
    st.session_state.problems = []
    st.session_state.transit_feedback = None
    st.session_state.ft_added = {f.key for f in p.free_text}
    st.session_state.ft_kept = set()


FORM_KEYS = [
    "age",
    "sex",
    "pregnant",
    "history",
    "symptoms",
    "other_symptoms",
    "onset",
    "transits_asked",
    "vaccines",
    "vaccines_asked",
    "prophylaxis",
    "exposures",
    "exposures_asked",
]


def keep_form_state() -> None:
    """Streamlit forgets a widget's value when the widget is not drawn (e.g. on the
    worldwide map view). Re-assigning the values each run keeps the form filled in."""
    for k in FORM_KEYS:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]


def apply_tour_step(n: int) -> None:
    """Load the guided demo at step ``n`` (see src/travel_triage/tour.py)."""
    step = TOUR_STEPS[n]
    p = tour_patient(step.stage)
    load_patient_into_form(p)
    p.route = [gaz.locate(s) for s in p.route]
    if step.show_errors:
        st.session_state.problems = form_problems(
            p,
            sex_chosen=True,
            prophylaxis_chosen=True,
            stop_name=lambda s: s.place or localized_country(s.country_code),
        )
    st.session_state.submitted = p if step.submitted else None
    st.session_state.update(
        tour_step=n, scroll_to=step.anchor, view="assess", demo_choice=None, editing=False
    )


def keep_route_table() -> None:
    """Called when the view changes: the table is not drawn on the worldwide map, so
    keep its last known content as the starting point for when the form comes back."""
    if "route_last" in st.session_state:
        st.session_state.route_df = st.session_state.route_last
        st.session_state.route_version += 1


def end_tour() -> None:
    st.session_state.tour_step = None


def on_load_demo(cases: dict) -> None:
    choice = st.session_state.get("demo_choice")
    if choice in cases:
        load_patient_into_form(to_patient(cases[choice]))
        st.session_state.update(tour_step=None, view="assess")


def on_clear() -> None:
    load_patient_into_form(Patient())
    st.session_state.update(sex=None, prophylaxis=None, demo_choice=None, tour_step=None, view="assess")


def go_to(view: str) -> None:
    keep_route_table()
    st.session_state.view = view


def route_from_table(df: pd.DataFrame) -> list[Stop]:
    stops = []
    for _, r in df.iterrows():
        code = gaz.country_code(r.get("country"), lang)
        if not code:
            continue
        place = r.get("place")
        place = "" if place is None or (isinstance(place, float) and pd.isna(place)) else str(place).strip()
        # A row whose Type is not chosen yet is read as a stay here; read_form reports it
        # as missing, so it never reaches an assessment that way.
        kind = route_table.parse_kind(r.get("kind")) or StopKind.STAY
        left_airport = route_table.parse_left_airport(r.get("left_airport"))
        stops.append(
            gaz.locate(
                Stop(
                    code,
                    place,
                    kind,
                    as_date(r.get("arrived")),
                    as_date(r.get("left")),
                    left_airport if kind == StopKind.TRANSIT else None,
                )
            )
        )
    return stops


# --------------------------------------------------------------------------
# rendering helpers
# --------------------------------------------------------------------------


def esc(text) -> str:
    """Escaped text for HTML content, with scientific names in italics."""
    return italic_html(html.escape(str(text)))


def attr(text) -> str:
    """Escaped text for an HTML attribute (title, href): no markup."""
    return html.escape(str(text))


def section(icon_name: str, title: str, accent: str, num: str = "", hint: str = "", anchor: str = "") -> None:
    """The heading that opens each part of the page: step number, icon, title and a short hint.

    ``accent`` is one of the design-system roles in assets/style.css: "navy" (patient and
    results), "teal" (travel, maps) or "amber" (things that need attention).
    ``anchor``: id to scroll to (guided demo).
    """
    anchor_attr = f" id='{anchor}'" if anchor else ""
    number = f"<span class='tt-num'>{esc(num)}</span>" if num else ""
    hint_html = f"<div class='tt-hint'>{esc(hint)}</div>" if hint else ""
    st.markdown(
        f"<div class='tt-section {accent}'{anchor_attr}>{number}"
        f"<span class='tt-ico'>{ICONS.get(icon_name, '')}</span>"
        f"<div class='tt-section-text'><h2>{esc(title)}</h2>{hint_html}</div></div>",
        unsafe_allow_html=True,
    )


def side_label(icon_name: str, text: str) -> None:
    """A small heading in the sidebar navigation panel."""
    st.markdown(f"<div class='tt-side-label'>{icon(icon_name)}{esc(text)}</div>", unsafe_allow_html=True)


def md_inline(text: str) -> str:
    """Escape, then turn **bold** into <b> (the only markup our sentences use)."""
    out = esc(text)
    parts = out.split("**")
    return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))


def source_table(statuses, t) -> str:
    """Each source with its last successful update, how long ago, and a coloured state."""
    rows = "".join(
        f"<tr><td><b>{esc(s.label)}</b></td>"
        f"<td>{s.last_success.strftime('%Y-%m-%d %H:%M') if s.last_success else '—'}</td>"
        f"<td>{esc(short_age(s.age_hours()))}</td>"
        f"<td><span class='tt-fresh {s.freshness()}'>{esc(t('fresh.' + s.freshness()))}</span></td></tr>"
        for s in statuses
    )
    head = "".join(
        f"<th>{esc(t(k))}</th>" for k in ("map.source", "map.last_update", "map.age", "map.status")
    )
    return (
        f"<div class='tt-sources-wrap'><table class='tt-sources'><thead><tr>{head}</tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def short_age(hours: float | None) -> str:
    if hours is None:
        return "—"
    if hours < 1:
        return f"{int(hours * 60)} min"
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} d"


def human_age(hours: float | None, t) -> str:
    if hours is None:
        return t.cap("sidebar.never")
    if hours < 1:
        return t.cap("sidebar.updated", age=f"{int(hours * 60)} min")
    if hours < 48:
        return t.cap("sidebar.updated", age=f"{hours:.0f} h")
    return t.cap("sidebar.updated", age=f"{hours / 24:.0f} d")


def evidence_rows(d: DiseaseAssessment, t, advice: bool) -> pd.DataFrame | None:
    rows, seen = [], set()
    items = [e for e in d.evidence if e.context_only == advice]
    for e in sorted(
        items,
        key=lambda e: (
            AUTHORITY_RANK.get(e.alert.source_authority, 9),
            -(e.alert.published or date.min).toordinal(),
        ),
    ):
        a = e.alert
        if a.alert_id in seen:
            continue
        seen.add(a.alert_id)
        _, until = alert_window(a, ref) if a.published else (None, None)
        rows.append(
            {
                t("evidence.source"): a.source_label,
                t("evidence.authority"): t.cap(f"authority.{a.source_authority}"),
                t("evidence.level"): a.severity or "—",
                t("evidence.status"): t.cap(f"status.{a.status}"),
                t("evidence.published"): a.published,
                t("evidence.until"): until,
                t("evidence.place"): e.place.display_label(localized_country),
                t("evidence.basis"): t.cap(f"basis.{e.place.basis}"),
                t("evidence.distance"): f"{e.distance_km} km" if e.distance_km is not None else "—",
                t("evidence.link"): a.url,
            }
        )
    return pd.DataFrame(rows) if rows else None


CATEGORY_CLASS = {
    "potential_exposure": "high",
    "possible_match": "low",
    "insufficient": "low",
    "no_match": "not_flagged",
}
BLOCKS = ("alert", "timing", "symptoms", "exposure")
# One icon per evidence block: where (geography), when (timing), what (symptoms), how (exposure).
BLOCK_ICONS = {
    "alert": "map-pin",
    "timing": "calendar-time",
    "symptoms": "activity-heartbeat",
    "exposure": "shield-check",
}
LEVEL_KEY = {
    "potential_exposure": "high",
    "possible_match": "low",
    "insufficient": "insufficient",
    "no_match": "not_flagged",
}


def card_blocks(d: DiseaseAssessment, t) -> str:
    """The evidence behind the result, in separate blocks: report or endemic area,
    dates and incubation, symptoms, then exposures, vaccines and transits."""
    best = next((f for f in d.findings if f.level == d.level), d.findings[0])
    grouped: dict[str, list[str]] = {b: [] for b in BLOCKS}
    seen = set()
    for r in best.reasons + d.modifiers:
        text = t.reason(r)
        if text not in seen:
            seen.add(text)
            grouped[evidence_block(r.code)].append(f"<li class='{r.kind}'>{esc(text)}</li>")
    blocks = "".join(
        f"<div class='tt-block {b}'><div class='tt-block-h'>{icon(BLOCK_ICONS[b])}{esc(t('block.' + b))}</div>"
        f"<ul class='tt-why'>{''.join(items)}</ul></div>"
        for b, items in grouped.items()
        if items
    )
    # Side by side on wide screens (where / when | what / how), one under the other on narrow ones.
    return f"<div class='tt-blocks'>{blocks}</div>"


def card_sources(d: DiseaseAssessment, t) -> str:
    """Who published the reports behind this result, and when (newest first, at most three)."""
    seen, chips = set(), []
    items = [e for e in d.evidence if e.counts_as_case_report]
    for e in sorted(items, key=lambda e: e.alert.published or date.min, reverse=True):
        a = e.alert
        label = f"{SHORT_SOURCE.get(a.source, a.source_label)} · {a.published.isoformat() if a.published else '—'}"
        if label in seen:
            continue
        seen.add(label)
        chips.append(f"<span class='tt-src-chip'>{esc(label)}</span>")
    if not chips:
        return ""
    more = len({e.alert.alert_id for e in items}) - len(chips)
    extra = f"<span class='tt-src-more'>+{more}</span>" if more > 0 and len(chips) >= 3 else ""
    return (
        f"<div class='tt-card-src'>{icon('file-text')}<span class='tt-card-src-h'>{esc(t('assess.evidence'))}</span>"
        f"{''.join(chips[:3])}{extra}</div>"
    )


def resistance_html(d: DiseaseAssessment, t) -> str:
    """Antimicrobial resistance on a disease card (amr.py): each reference note for the places
    this disease matched, with what to do, its source and year and its audit trail; then any
    matched report whose title mentions resistance. Always open: it changes treatment today."""
    notes = []
    for r in d.resistance:
        n = r.note
        audit = "".join(audit_html(a, t) for a in r.audit)
        notes.append(
            f"<div class='tt-amr-note'><div class='tt-amr-head'><span class='tt-amr-kind {n.kind}'>"
            f"{esc(t.cap('amr.kind.' + n.kind))}</span><span class='tt-amr-status'>"
            f"{esc(t.cap('amr.status.' + n.status))}</span><span class='tt-amr-where'>"
            f"{esc(t.cap('amr.where', places=', '.join(r.places)))}</span></div>"
            f"<div class='tt-amr-finding'>{esc(t.amr_field(n, 'finding'))}</div>"
            f"<div class='tt-amr-action'>{esc(t.amr_field(n, 'action'))}</div>"
            f"<ul class='tt-audit'>{audit}</ul>"
            f"<div class='tt-amr-data'>{esc(t('amr.data', source=n.source, year=n.year))} "
            f"<a class='tt-ref' href='{attr(n.source_url)}' target='_blank' rel='noopener'>"
            f"{esc(t('host.source'))}</a></div></div>"
        )
    signals = "".join(
        f"<li><a href='{attr(s.url)}' target='_blank' rel='noopener'>{esc(s.title)}</a> "
        f"<span>{esc(t('amr.signal', source=s.source, date=s.published.isoformat() if s.published else '—', authority=t('authority.' + s.authority)))}</span></li>"
        for s in d.resistance_signals
    )
    if signals:
        signals = (
            f"<div class='tt-amr-signals'><b>{esc(t('amr.signal_title'))}</b>"
            f"<span class='tt-amr-hint'>{esc(t('amr.signal_hint'))}</span><ul>{signals}</ul></div>"
        )
    if not (notes or signals):
        return ""
    return (
        f"<div class='tt-amr'>{icon('shield-check')}<div class='tt-amr-body'><b class='tt-amr-h'>"
        f"{esc(t('amr.title'))}</b>{''.join(notes)}{signals}</div></div>"
    )


def isolation_chip(isolate: bool, t, now: bool = False) -> str:
    """'Isolate if suspected' (or 'Isolate now' in the same-day box), or 'No isolation needed'."""
    if isolate:
        label = t("assess.isolate_now") if now else t("tag.isolate")
        return f"<span class='tt-iso' title='{attr(t('tag.isolate_help'))}'>{icon('door')}{esc(label)}</span>"
    return f"<span class='tt-noiso' title='{attr(t('tag.no_isolation_help'))}'>{esc(t('tag.no_isolation'))}</span>"


def render_disease(d: DiseaseAssessment, t, compact: bool = False) -> None:
    """One disease card. ``compact``: tighter spacing, for the two-column Tier 3 list."""
    dis = d.disease
    lvl = CATEGORY_CLASS[d.category]
    tags = [t(f"category.{d.category}")] if d.level != Level.NOT_FLAGGED else []
    if any(f.link == "outbreak" for f in d.findings):
        tags.append(t.cap("tag.outbreak"))
    if any(f.link == "endemic" for f in d.findings):
        tags.append(t.cap("tag.endemic"))
    if d.must_not_miss and not d.act_today:
        tags.append(t.cap("tag.must_not_miss"))
    act = (
        f"<span class='tt-act' title='{attr(t('act_today.help'))}'>{esc(t('tag.act_today'))}</span>"
        if d.act_today
        else ""
    )
    # Isolation is a separate question from "act today" (falciparum malaria is
    # act-today but needs no isolation in the UK): its own chip, on every flagged card.
    if d.level != Level.NOT_FLAGGED and d.isolate:
        act += isolation_chip(True, t)
    elif d.act_today:
        act += isolation_chip(False, t)
    flag = (
        f"<div class='tt-flag'>{icon('alert-triangle')}<span>{esc(t.disease_field(dis, 'red_flag'))}</span></div>"
        if dis.red_flag and d.level != Level.NOT_FLAGGED
        else ""
    )
    safety = "".join(
        f"<div class='tt-flag'>{icon('alert-triangle')}<span>{esc(t('safety.' + code))}</span></div>"
        for code in (d.safety if d.level != Level.NOT_FLAGGED else [])
    )
    tests = (
        f"<div class='tt-tests'>{icon('flask')}<div><b>{esc(t('assess.tests'))}</b>"
        f"<span>{esc(t.disease_field(dis, 'suggested_tests'))}</span></div></div>"
        if d.level != Level.NOT_FLAGGED and dis.suggested_tests
        else ""
    )
    resistance = resistance_html(d, t) if d.level != Level.NOT_FLAGGED else ""
    st.markdown(
        f"<div class='tt-card {lvl}{' compact' if compact else ''}'><div class='tt-card-head'>"
        f"<div class='tt-card-title'><span class='tt-name'>{esc(t.disease_field(dis, 'name'))}</span></div>"
        f"<div class='tt-card-tags'>{act}"
        + "".join(f"<span class='tt-tag'>{esc(x)}</span>" for x in tags)
        + f"</div></div><div class='tt-card-body'>{card_blocks(d, t)}{flag}{safety}{tests}{resistance}"
        f"{card_sources(d, t)}</div></div>",
        unsafe_allow_html=True,
    )

    with st.expander(t("assess.details"), icon=":material/menu_book:"):
        # Other stops that also matched (the card above shows the strongest one).
        best = next((f for f in d.findings if f.level == d.level), d.findings[0])
        others = [f for f in d.findings if f is not best and f.level == d.level]
        if others:
            st.markdown(
                f"<div class='tt-panel-h'>{esc(t('assess.other_stops'))}</div><ul class='tt-why'>"
                + "".join(
                    f"<li class='{r.kind}'>{esc(t.reason(r))}</li>"
                    for f in others
                    for r in f.reasons
                    if evidence_block(r.code) in ("alert", "timing")
                )
                + "</ul>",
                unsafe_allow_html=True,
            )

        table = evidence_rows(d, t, advice=False)
        if table is not None:
            st.markdown(f"<div class='tt-panel-h'>{esc(t('assess.evidence'))}</div>", unsafe_allow_html=True)
            st.dataframe(
                table.head(8),
                hide_index=True,
                column_config={
                    t("evidence.link"): st.column_config.LinkColumn(display_text=t.cap("world.open"))
                },
            )
            notes = [t("evidence.level_note")]
            scales = sorted(
                {e.alert.level_scale for e in d.evidence if e.alert.level_scale and e.alert.severity}
            )
            notes += scales
            if len(table) > 8:
                notes.append(t("evidence.more", n=len(table) - 8))
            st.caption(" · ".join(notes))
        advice = evidence_rows(d, t, advice=True)
        if advice is not None:
            st.markdown(f"<div class='tt-panel-h'>{esc(t('assess.advice'))}</div>", unsafe_allow_html=True)
            st.caption(t("assess.advice_note"))
            st.dataframe(
                advice[
                    [t("evidence.source"), t("evidence.published"), t("evidence.place"), t("evidence.link")]
                ].head(5),
                hide_index=True,
                column_config={
                    t("evidence.link"): st.column_config.LinkColumn(display_text=t.cap("world.open"))
                },
            )
        st.markdown(details_panel(d, t), unsafe_allow_html=True)


def _iso(d: date | None) -> str:
    return d.isoformat() if d else "—"


def _lab_range(lab) -> str:
    """The reference range stored with the result, e.g. "0.04–0.5"; empty when the record has none."""
    if lab.low is not None and lab.high is not None:
        return f"{lab.low:g}–{lab.high:g}"
    if lab.high is not None:
        return f"≤ {lab.high:g}"
    if lab.low is not None:
        return f"≥ {lab.low:g}"
    return ""


def cited_record_items(host_alerts) -> dict[str, int]:
    """Record entries (medications, blood results) that a record or medication check cites in its
    audit trail, with the tier of that check. Used only to point at them in the GP record."""
    cited: dict[str, int] = {}
    for h in host_alerts or []:
        for a in h.audit:
            rid = a.params.get("id") if a.kind == "record" else None
            if rid:
                cited[rid] = min(cited.get(rid, 9), h.tier)
    return cited


def tier_tile(n: int, count: int) -> str:
    """One "at a glance" tile: the count, "Tier n" and what the tier means; a link to its results."""
    name, _, meaning = t(f"tier.{n}").partition(" · ")
    return (
        f"<a class='tt-tile tier{n}' href='#tt-tier{n}'><div class='n'>{count}</div>"
        f"<div class='l'><b>{esc(name)}</b>{esc(meaning)}</div></a>"
    )


def not_flagged_html(items: list[DiseaseAssessment], t) -> str:
    """Diseases linked to the route that the rules set aside, one compact row each: the name, the
    reasons against (why it was set aside) as a list, then the reasons for on one line, and the references.
    The same reasons the full card showed, in much less height."""
    rows = []
    for d in items:
        best = next((f for f in d.findings if f.level == d.level), d.findings[0])
        against, support, seen = [], [], set()
        for r in best.reasons + d.modifiers:
            text = t.reason(r)
            if text not in seen:
                seen.add(text)
                (against if r.kind == "against" else support).append(text)
        reasons = "".join(f"<li class='against'>{esc(x)}</li>" for x in against)
        reasons += f"<li class='info'>{esc(' · '.join(support))}</li>" if support else ""
        links = "".join(
            f"<a class='tt-ref' href='{attr(url)}' target='_blank' rel='noopener'>{name}</a>"
            for name, url in (("CDC", d.disease.source_cdc), ("WHO", d.disease.source_who))
            if url
        )
        rows.append(
            f"<div class='tt-nf-row'><div class='tt-nf-name'><span>{esc(t.disease_field(d.disease, 'name'))}</span>"
            f"<span class='tt-nf-links'>{links}</span></div><ul class='tt-why tt-nf-why'>{reasons}</ul></div>"
        )
    return f"<div class='tt-nf'>{''.join(rows)}</div>"


def gp_record_html(rec, t, cited: dict[str, int] | None = None) -> str:
    """The linked GP record (synthetic FHIR), read-only and complete: every condition, medication,
    blood result, immunisation and travel entry, each in its own row so it can be scanned.

    ``cited``: record entries used by a record or medication check (see cited_record_items); they get
    a small "cited by Tier n check" label, which says where the check got its data, not a risk level.
    """
    cited = cited or {}

    def mark(rid: str) -> tuple[str, str]:
        if rid not in cited:
            return "", ""
        label = f"<span class='tt-gp-cited'>{esc(t('gp.cited', tier=cited[rid]))}</span>"
        return " cited", label

    def block(kind: str, title: str, n: int, body: str) -> str:
        count = f"<span class='tt-gp-count'>{n}</span>" if n else ""
        body = body if n else f"<div class='tt-gp-none'>{esc(t('gp.none'))}</div>"
        return f"<section class='tt-gp-sec {kind}'><div class='tt-gp-h'>{esc(title)}{count}</div>{body}</section>"

    conditions = "".join(
        f"<div class='tt-gp-row'><span class='tt-gp-main'>{esc(c.text)}</span>"
        f"<span class='tt-gp-date'>{esc(t.cap('gp.since', date=c.onset.isoformat()) if c.onset else '')}</span></div>"
        for c in rec.conditions
    )

    meds = []
    for m in rec.medications:
        cls, label = mark(m.id)
        status = (m.status or "unknown").lower()
        dose = " · ".join(x for x in (m.dose, m.route) if x)
        meta = [
            t("gp.since", date=m.start.isoformat()) if m.start else "",
            t("gp.until", date=m.end.isoformat()) if m.end else "",
            m.source,
        ]
        meds.append(
            f"<div class='tt-gp-med{cls}'><div class='tt-gp-line'><b>{esc(m.text)}</b>"
            f"<span class='tt-gp-status {attr(status)}'>{esc(cap(t.label('gp.status', status, status)))}</span></div>"
            + (f"<div class='tt-gp-dose'>{esc(dose)}</div>" if dose else "")
            + f"<div class='tt-gp-meta'>{esc(cap(' · '.join(x for x in meta if x)))}</div>{label}</div>"
        )

    lab_rows = []
    for lab in sorted(rec.labs, key=lambda x: x.on or date.min, reverse=True):
        flag = (
            "H"
            if lab.high is not None and lab.value > lab.high
            else "L"
            if lab.low is not None and lab.value < lab.low
            else ""
        )
        cls, _ = mark(lab.id)
        name = re.sub(r"\s*\[.*$", "", lab.name)
        pill = f"<span class='tt-gp-flag {flag}'>{esc(t.cap('gp.flag.' + flag))}</span>" if flag else ""
        unit = lab.unit.replace("10*9", "10^9")
        lab_rows.append(
            f"<tr class='{cls.strip()}'><td class='tt-gp-test'>{esc(name)}</td>"
            f"<td class='tt-gp-val'><b>{lab.value:g}</b> <span>{esc(unit)}</span>{pill}</td>"
            f"<td class='tt-gp-ref'>{esc(_lab_range(lab))}</td><td class='tt-gp-on'>{esc(_iso(lab.on))}</td></tr>"
        )
    labs = (
        "<table class='tt-gp-labs'><thead><tr>"
        + "".join(
            f"<th>{esc(t(k))}</th>" for k in ("gp.col.test", "gp.col.result", "gp.col.range", "gp.col.date")
        )
        + f"</tr></thead><tbody>{''.join(lab_rows)}</tbody></table>"
        if lab_rows
        else ""
    )
    lab_tiers = sorted({cited[lab.id] for lab in rec.labs if lab.id in cited})
    if lab_tiers:  # one key under the table instead of a label in every row
        labs += "".join(
            f"<div class='tt-gp-key'><span class='tt-gp-cited'>{esc(t('gp.cited', tier=n))}</span>"
            f"<span>{esc(t.cap('gp.cited_rows'))}</span></div>"
            for n in lab_tiers
        )

    imms = "".join(
        f"<div class='tt-gp-row'><span class='tt-gp-main'>{esc(i.text)}</span>"
        f"<span class='tt-gp-date'>{esc(_iso(i.on))}</span></div>"
        for i in rec.immunizations
    )
    travel = "".join(
        f"<div class='tt-gp-row'><span class='tt-gp-main'><b>{esc(localized_country(x.country_code))}</b></span>"
        f"<span class='tt-gp-date'>{esc(x.start.isoformat() if x.start else '?')} – "
        f"{esc(x.end.isoformat() if x.end else '?')}</span></div>"
        + (f"<div class='tt-gp-note'>{esc(x.note)}</div>" if x.note else "")
        for x in rec.travel
    )
    return (
        "<div class='tt-gp'>"
        + block("meds", t("gp.medications"), len(rec.medications), "".join(meds))
        + block("labs", t("gp.labs"), len(rec.labs), labs)
        + block("cond", t("gp.conditions"), len(rec.conditions), conditions)
        + block("travel", t("gp.travel"), len(rec.travel), travel)
        + block("imm", t("gp.immunizations"), len(rec.immunizations), imms)
        + "</div>"
    )


AUDIT_ID = re.compile(r"^(MedicationStatement|Observation)( [^:\s]+)?: ")


def audit_html(a, t) -> str:
    """One audit line. A record line starts with the FHIR resource and its id
    ("MedicationStatement brief_4-med-1: ..."): the id moves to a small line underneath,
    so the clinical content reads first and the reference is still there to check."""
    text = audit_text(a, t)
    m = AUDIT_ID.match(text) if a.kind == "record" else None
    ref_line = ""
    if m:
        text = text[m.end() :]
        text = text[:1].upper() + text[1:]
        ref_line = f"<span class='tt-audit-id'>{esc(m.group(1) + (m.group(2) or ''))}</span>"
    return (
        f"<li><span class='tt-audit-k {a.kind}'>{esc(t('host.kind.' + a.kind))}</span>"
        f"<span class='tt-audit-t'>{esc(text)}{ref_line}</span></li>"
    )


def host_alerts_html(alerts, t) -> str:
    """Record and medication checks, each with its audit trail (record field, travel, rule)."""
    items = []
    for h in alerts:
        audit = "".join(audit_html(a, t) for a in h.audit)
        src = (
            f"<a class='tt-ref' href='{attr(h.source)}' target='_blank' rel='noopener'>{esc(t('host.source'))}</a>"
            if h.source
            else ""
        )
        items.append(
            f"<div class='tt-host {h.priority}'><div class='tt-host-head'>"
            f"<span class='tt-pill {'urgent' if h.priority == 'immediate' else 'important'}'>"
            f"{esc(t('host.priority.' + h.priority))}</span>"
            f"<span class='tt-host-msg'>{esc(t('host.' + h.rule, **h.params))}</span></div>"
            f"<ul class='tt-audit'>{audit}</ul>{src}</div>"
        )
    return "".join(items)


def details_panel(d: DiseaseAssessment, t) -> str:
    """Reference facts and the questions to ask, side by side, with sources underneath."""
    dis = d.disease
    typical = re.sub(r"\s*\(.*\)\s*$", "", t.disease_field(dis, "incubation_typical")).strip()
    incubation = t("facts.incubation_value", min=_n(dis.incubation_min_days), max=_n(dis.incubation_max_days))
    if typical:
        incubation += " · " + t("facts.typical", typical=typical)
    facts = [
        (t("facts.incubation"), incubation),
        (t("facts.transmission"), t.disease_field(dis, "transmission")),
        (t("patient.symptoms"), t.disease_field(dis, "key_symptoms")),
        (t("facts.regions"), t.disease_field(dis, "endemic_regions")),
        (t("facts.season"), _clean_ref_text(t.disease_field(dis, "seasonality"))),
    ]
    rows = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts if v)
    qs = [
        q.strip()
        for q in re.findall(r"[^?？؟]+(?:[?？؟]|$)", t.disease_field(dis, "followup_questions"))
        if q.strip()
    ]
    questions = (
        f"<div><div class='tt-panel-h'>{esc(t('assess.questions'))}</div><ul class='tt-checks'>"
        + "".join(f"<li>{esc(q)}</li>" for q in qs)
        + "</ul></div>"
        if qs
        else ""
    )
    links = "".join(
        f"<a class='tt-ref' href='{attr(url)}' target='_blank' rel='noopener'>{name}</a>"
        for name, url in (("CDC", dis.source_cdc), ("WHO", dis.source_who))
        if url
    )
    prov = (
        f"<span class='tt-prov' title='{attr(t.disease_field(dis, 'verification_notes'))}'>{esc(t('assess.provisional_short'))}</span>"
        if dis.provisional
        else ""
    )
    foot = (
        f"<div class='tt-panel-foot'><span>{esc(t('assess.references'))}</span>{links}{prov}</div>"
        if links or prov
        else ""
    )
    return (
        f"<div class='tt-panel'><div class='tt-panel-grid'><div><div class='tt-panel-h'>{esc(t('facts.header'))}</div>"
        f"<dl class='tt-facts'>{rows}</dl></div>{questions}</div>{foot}</div>"
    )


def _clean_ref_text(text: str) -> str:
    """Reference-table text without working notes: '(CDC)' tags and 'not stated' remarks."""
    parts = [p.strip() for p in (text or "").split(";")]
    parts = [re.sub(r"\s*\((CDC|WHO)\)", "", p) for p in parts if p and "not stated" not in p.lower()]
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


def _n(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


# --------------------------------------------------------------------------
# page
# --------------------------------------------------------------------------

init_state()
keep_form_state()
# Demo patients in two groups: the brief's four scenarios and control first, then the
# earlier cases (other diseases, the stopover prompt, the guided demo patient).
# The showcase case (marked `showcase` in demo_cases.json) comes first, in its own group,
# and is selected when the app opens: one patient that shows the main features for a demo.
_more_cases = load_demo_cases()
demo_groups = {
    "showcase": [c for c in _more_cases if c.get("showcase")],
    "brief": load_brief_scenarios(),
}
# The other cases (earlier diseases, the stopover prompt) stay out of the sidebar so a demo
# offers fewer choices. "Show all demo patients" in Advanced settings lists them again (the
# tests use it); the guided demo uses its own case either way.
if st.session_state.get("show_all_demos"):
    demo_groups["more"] = [c for c in _more_cases if not c.get("showcase")]
demo_cases = {c["id"]: c for cases in demo_groups.values() for c in cases}
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

# ---- top navigation bar: brand, the three pages, language ------------------------------------------
NAV_ICONS = {
    "overview": ":material/space_dashboard:",
    "assess": ":material/stethoscope:",
    "world": ":material/public:",
}
# Header row: the logo, large, on the page background, with the language on the right.
with st.container(key="sitehead"):
    head_logo, head_lang = st.columns([5, 1], vertical_alignment="center", gap="small")
    head_logo.markdown(
        f"<div class='tt-sitelogo'><img src='{brand_url('logo-horizontal.png')}' alt='Travel Triage'></div>",
        unsafe_allow_html=True,
    )
    with head_lang:
        langs = available_languages()
        lang = st.selectbox(
            "Language / Idioma",
            list(langs),
            index=list(langs).index("en"),
            format_func=lambda c: langs[c],
            key="lang",
            on_change=keep_route_table,
            label_visibility="collapsed",
        )
t = Translator(lang, reference=ref)


def localized_country(code: str) -> str:
    return gaz.country_name(code, lang)


if t.direction == "rtl":
    st.markdown(
        """<style>
        [data-testid="stAppViewContainer"], [data-testid="stSidebar"] { direction: rtl; }
        [data-testid="stAppViewContainer"] iframe, .tt-tl-axis, .tt-tl-track { direction: ltr; }
        .tt-why, .tt-errors ul, .tt-redflags ul { padding-left: 0; padding-inline-start: 1.2rem; }
        a[href^="http"], code { unicode-bidi: isolate; }
        </style>""",
        unsafe_allow_html=True,
    )

# Navigation bar below it: the three pages.
with st.container(key="topnav"):
    # Re-assigning the value makes the browser redraw the chosen view after a language
    # change (the option labels change, and the radio otherwise showed nothing selected).
    st.session_state.view = st.session_state.view
    st.radio(
        t("view.title"),
        ["overview", "assess", "world"],
        key="view",
        on_change=keep_route_table,
        horizontal=True,
        label_visibility="collapsed",
        format_func=lambda v: f"{NAV_ICONS[v]} {t(f'view.{v}')}",
    )

# The sidebar holds the tools around the main pages: guided demo, demo patients,
# settings and the freshness of each source.
with st.sidebar:
    side_label("route", t("tour.sidebar_title"))
    tour_box = st.container()  # filled below, once the tour helpers are defined

    side_label("users-group", t("sidebar.demo"))
    st.segmented_control(
        t("sidebar.demo_group"),
        list(demo_groups),
        key="demo_group",
        format_func=lambda g: t(f"sidebar.demo_group_{g}", n=len(demo_groups[g])),
        on_change=lambda: st.session_state.update(demo_choice=None),
        label_visibility="collapsed",
        width="stretch",
    )
    demo_ids = [c["id"] for c in demo_groups[st.session_state.demo_group or "showcase"]]
    if st.session_state.get("demo_choice") not in demo_ids:
        # The showcase group is ready to load; the other groups start with no choice.
        st.session_state.demo_choice = (
            demo_ids[0] if (st.session_state.demo_group or "showcase") == "showcase" else None
        )
    demo_id = st.selectbox(
        t("sidebar.demo"),
        demo_ids,
        index=None,
        key="demo_choice",
        label_visibility="collapsed",
        placeholder=t("sidebar.demo_none"),
        format_func=lambda k: demo_cases[k]["title"] if k in demo_cases else t("sidebar.demo_none"),
    )
    selected_demo = demo_cases.get(demo_id)
    if selected_demo:
        st.caption(italic_md(selected_demo["summary"]))
    b1, b2 = st.columns(2)
    b1.button(
        t("sidebar.demo_load"),
        on_click=on_load_demo,
        args=(demo_cases,),
        type="primary",
        disabled=selected_demo is None,
        width="stretch",
    )
    b2.button(t("sidebar.clear"), on_click=on_clear, width="stretch")

    with st.expander(t("sidebar.settings"), icon=":material/tune:"):
        st.checkbox(t("sidebar.show_all_demos"), key="show_all_demos")
        margin = st.slider(
            t("sidebar.margin"),
            0,
            21,
            ref.settings["timing"]["incubation_margin_days"],
            help=t("sidebar.margin_help"),
            key="margin",
        )
        st.caption(t("sidebar.margin_caption"))

    side_label("database", t("sidebar.data"))
    # Green: updated recently. Amber: late (a run was missed). Red: out of date, never
    # updated or the last run failed. The state comes from SourceStatus.freshness().
    st.markdown(
        "<div class='tt-src-list'>"
        + "".join(
            f"<div class='tt-src {s.freshness()}'><span class='tt-dot {s.freshness()}'></span>"
            f"<div class='tt-src-text'><b>{esc(s.label)}</b><span>{esc(human_age(s.age_hours(), t))}</span>"
            f"<span class='tt-fresh {s.freshness()}'>{esc(t('fresh.' + s.freshness()))}</span></div></div>"
            for s in statuses
        )
        + "</div>",
        unsafe_allow_html=True,
    )
    st.caption(t("sidebar.schedule") + " " + t("sidebar.alerts_count", n=len(alerts)))


# ---- header ---------------------------------------------------------------------------
# Background art: static/img/world.svg, drawn from Natural Earth (public domain)
# by scripts/build_banner_art.py. The source badges and the three figures on the right
# come from the same source status as the sidebar (nothing here is invented).
def hero_html() -> str:
    """Overview header. Counts and source freshness live only in the KPI cards and the sidebar."""
    if statuses:
        badges = "".join(
            f"<span class='tt-hero-src' title='{attr(s.label)}: {attr(t('fresh.' + s.freshness()))}'>"
            f"{esc(SHORT_SOURCE.get(s.source, s.label))}</span>"
            for s in statuses
        )
    else:
        badges = "".join(f"<span class='tt-hero-src'>{esc(x)}</span>" for x in t("chip.sources").split(" · "))
    pics = [(n, u) for n in ("microbes", "syringe") if (u := art_url(n))]
    art = (
        "<div class='tt-banner-ill' aria-hidden='true'>"
        + "".join(f"<img class='tt-ill-{n}' src='{u}' alt=''>" for n, u in pics)
        + "</div>"
        if pics
        else ""
    )
    return (
        f"<div class='tt-banner{' has-ill' if pics else ''}'><div class='tt-banner-art'></div>{art}"
        "<div class='tt-banner-text'>"
        f"<div class='tt-kicker'>{esc(t('app.kicker'))}</div>"
        # The name and slogan are already in the logo above, so the big title says what the page does.
        f"<h1><b class='tt-h1-a'>{esc(t('hero.title_a'))}</b> <b class='tt-h1-b'>{esc(t('hero.title_b'))}</b></h1>"
        f"<div class='tt-sub'>{esc(t('app.tagline'))}</div>"
        f"<div class='tt-hero-row'><span class='tt-hero-label'>{esc(t('hero.sources'))}</span>{badges}</div>"
        f"<div class='tt-chips'><span class='tt-chip'><span class='tt-chip-ico'>{ICONS['lock']}</span>{esc(t('chip.privacy'))}</span>"
        f"<span class='tt-chip'><span class='tt-chip-ico'>{ICONS['search']}</span>{esc(t('chip.explainable'))}</span></div>"
        "</div></div>"
    )


PAGE_ICONS = {"assess": "stethoscope", "world": "world"}


def page_head(view: str) -> str:
    """Compact title bar of the patient and worldwide-map pages (the overview has the full header)."""
    return (
        f"<div class='tt-pagehead'><span class='tt-pagehead-ico'>{ICONS[PAGE_ICONS[view]]}</span>"
        f"<div><div class='tt-pagehead-kicker'>Travel Triage</div><h1>{esc(t('view.' + view))}</h1>"
        f"<div class='tt-pagehead-sub'>{esc(t('page.' + view + '_sub'))}</div></div></div>"
    )


st.markdown(
    (hero_html() if st.session_state.view == "overview" else page_head(st.session_state.view))
    + f"<div class='tt-disclaimer'>{icon('info-circle')}<div>{md_inline(t('app.disclaimer'))}</div></div>",
    unsafe_allow_html=True,
)

# Data freshness: the collector should update the database about every 6 hours.
# If no update has succeeded for a day, say so clearly before anything else.
if not alerts_ok:
    st.markdown(
        f"<div class='tt-stale' id='tt-stale'><div class='tt-stale-head'>{icon('alert-triangle')}"
        f"{esc(t('stale.unavailable_title'))}</div>{md_inline(t('stale.unavailable_body'))}</div>",
        unsafe_allow_html=True,
    )
elif health is not None and health.stale:
    oldest = health.oldest_success_at
    age = (datetime.now(oldest.tzinfo) - oldest).total_seconds() / 3600 if oldest else None
    if age is None:
        body = t("stale.body_never")
    elif age >= 48:
        body = t("stale.body_days", days=f"{age / 24:.0f}")
    else:
        body = t("stale.body", age=f"{age:.0f} h")
    st.markdown(
        f"<div class='tt-stale' id='tt-stale'><div class='tt-stale-head'>{icon('alert-triangle')}"
        f"{esc(t('stale.title'))}</div>{md_inline(body)}</div>",
        unsafe_allow_html=True,
    )


# ---- worldwide outbreak map (no patient) ----------------------------------------------------------
LAYER_DIR = LAYERS_FILE.parent


def risk_layer_picker(key: str, default: str | None):
    """Choice of world risk map (about 5 km detail); returns (name, metadata, png) or None."""
    layers = ref.grid.layers if ref.grid else {}
    if not layers:
        return None
    choice = st.segmented_control(
        t("world.risk_layer"),
        [None, *layers],
        default=default if default in layers else None,
        key=key,
        format_func=lambda lid: t("world.risk_none") if lid is None else t(f"layer.{lid}"),
        help=t("world.risk_help"),
    )
    return (t(f"layer.{choice}"), layers[choice], LAYER_DIR / f"{choice}.png") if choice in layers else None


def map_note(*, patient_route: bool = False, amr: bool = False) -> None:
    """Show separate keys for report precision, publisher colour, the patient route and, on the
    world map, the known-resistance outlines."""
    precision = "".join(
        f"<span><i class='tt-map-symbol {shape}'></i>{esc(t('map.precision_' + shape))}</span>"
        for shape in ("city", "region", "country")
    )
    publishers = "".join(
        f"<span><i class='tt-dot' style='background:{colour}'></i>{esc(t.cap('authority.' + publisher))}</span>"
        for publisher, colour in AUTHORITY_COLOURS.items()
        if publisher != "government_advisory"
    )
    amr_key = (
        f"<div class='tt-map-key'><b>{esc(t('amr.layer'))}</b>"
        f"<span><i class='tt-amr-key'></i>{esc(t('amr.legend'))}</span></div>"
        if amr
        else ""
    )
    route = ""
    if patient_route:
        route = (
            f"<div class='tt-map-key'><b>{esc(t('map.layer_route'))}</b>"
            f"<span><i class='tt-dot' style='background:{STAY_COLOUR}'></i>{esc(t.cap('route.stay'))}</span>"
            f"<span><i class='tt-dot' style='background:{TRANSIT_COLOUR}'></i>{esc(t.cap('route.transit'))}</span>"
            f"<span>{esc(t('map.route_symbols'))}</span></div>"
        )
    st.markdown(
        f"<div class='tt-map-note'>{icon('info-circle')}<div>"
        f"<div class='tt-map-key'><b>{esc(t('map.precision'))}</b>{precision}</div>"
        f"<div class='tt-map-key'><b>{esc(t('map.publisher_colours'))}</b>{publishers}</div>"
        f"{route}{amr_key}</div></div>",
        unsafe_allow_html=True,
    )


# Legal notice, kept in English in every language (see LICENSE).
COPYRIGHT = (
    "© 2026 The Travel Triage team. All rights reserved. Public for evaluation and demonstration only."
)


def footer() -> None:
    st.markdown(
        f"<div class='tt-footer'><div>{icon('lock')}<span>{md_inline(t('app.privacy'))}</span></div>"
        f"<div class='tt-footer-credits'>{esc(t('app.credits'))}</div>"
        f"<div class='tt-footer-copyright'>{esc(COPYRIGHT)}</div></div>",
        unsafe_allow_html=True,
    )


def risk_legend(risk_layer) -> None:
    if not risk_layer:
        return
    meta = risk_layer[1]
    version = meta.get("version", "")
    year = version.split("_")[2][:4] if version.count("_") >= 2 else meta.get("downloaded", "")[:4]
    meaning = {
        "fraction": "map.layer_fraction",
        "probability": "map.layer_probability",
    }.get(meta.get("unit"))
    st.markdown(
        f"<div class='tt-legend'><span>{esc(t('world.risk_low'))}</span>"
        f"<span class='tt-legend-bar' style='--c:{attr(meta['colour'])}'></span><span>{esc(t('world.risk_high'))}</span>"
        f"<span class='tt-legend-src'>{esc(meta['title'])} · {esc(meta['source'])} "
        f"({esc(year)}, {esc(meta['licence'])})</span>"
        + (f"<span class='tt-legend-src'>{esc(t(meaning))}</span>" if meaning else "")
        + f"<span class='tt-legend-src'>{esc(t('world.risk_res'))}</span></div>",
        unsafe_allow_html=True,
    )


def render_world() -> None:
    st.markdown("<div id='tt-world'></div>", unsafe_allow_html=True)  # the page title says what this is
    today = date.today()
    reports = filter_alerts(alerts)
    present = sorted(
        {a.disease_id for a in reports},
        key=lambda d: ref.diseases[d].name if d in ref.diseases else d,
    )
    report_countries = {p.country_code for a in reports for p in a.places if p.country_code}
    publishers = {a.source: a.source_label for a in reports}
    earliest = min((a.published for a in reports if a.published), default=today)
    dates_complete = True
    until = None
    with st.container(border=True, key="card_world_filters"):
        c1, c2, c3, c4 = st.columns([2, 1.3, 1.3, 1.2])
        chosen = c1.multiselect(
            t("world.diseases"),
            present,
            key="world_diseases",
            placeholder=t("world.all"),
            format_func=lambda d: t.disease(d, ref.diseases[d].name if d in ref.diseases else d),
        )
        auths = c2.multiselect(
            t("world.publisher_type"),
            ["official_agency", "secondary", "news"],
            key="world_auth",
            placeholder=t("world.all"),
            format_func=lambda v: t.cap(f"authority.{v}"),
        )
        stats = c3.multiselect(
            t("world.status"),
            ["active", "unknown", "closed", "historical"],
            default=["active", "unknown"],
            key="world_status",
            format_func=lambda v: t.cap(f"status.{v}"),
        )
        period = c4.select_slider(
            t("evidence.published"),
            [30, 90, 180, 365, 730, "custom"],
            value=180,
            key="world_days",
            format_func=lambda d: t("world.custom_period") if d == "custom" else t("world.days", n=d),
        )
        since = None
        if period == "custom":
            bounds = st.date_input(
                t("world.custom_period"),
                value=(min(today, max(earliest, today - timedelta(days=180))), today),
                min_value=min(earliest, today),
                max_value=today,
                key="world_date_range",
            )
            dates_complete = len(bounds) == 2
            if dates_complete:
                since, until = bounds
        else:
            since = today - timedelta(days=period)
        search, geography = st.columns(2)
        query = search.text_input(t("world.disease_search"), key="world_disease_query").strip()
        selected_countries = geography.multiselect(
            t("world.countries"),
            sorted(report_countries, key=lambda code: localized_country(code).casefold()),
            key="world_countries",
            placeholder=t("world.all"),
            format_func=localized_country,
        )
        region_col, publisher_col = st.columns(2)
        region_options = {region for a in reports for p in a.places if (region := p.region_key)}

        def region_label(region):
            country, name = region
            return f"{name} ({localized_country(country)})"

        selected_regions = region_col.multiselect(
            t("world.regions"),
            sorted(region_options, key=lambda region: (region_label(region).casefold(), region)),
            key="world_regions",
            placeholder=t("world.all"),
            format_func=region_label,
        )
        selected_publishers = publisher_col.multiselect(
            t("world.reporting_orgs"),
            sorted(publishers, key=lambda publisher: (publishers[publisher].casefold(), publisher)),
            key="world_publishers",
            placeholder=t("world.all"),
            format_func=publishers.__getitem__,
        )
    if not dates_complete:
        st.info(t("world.complete_period"), icon=":material/info:")
        return
    if query:
        matched = {d.id for d in disease_matcher().match(query, lang=lang)}
        title_query = key(query)
        reports = [
            a for a in reports if a.disease_id in matched or (title_query and title_query in key(a.title))
        ]
    shown = filter_alerts(
        reports,
        diseases=set(chosen),
        authorities=set(auths),
        statuses=set(stats),
        since=since,
        until=until,
        countries=set(selected_countries),
        regions=set(selected_regions),
        sources=set(selected_publishers),
    )
    countries = {p.country_code for a in shown for p in a.places if p.country_code}
    precise = sum(1 for a in shown if any(p.precision in ("city", "admin1") for p in a.places))
    regions = {region for a in shown for p in a.places if (region := p.region_key)}
    st.markdown(
        "<div class='tt-tiles five'>"
        f"<div class='tt-tile blue'><span class='tt-tile-ico'>{ICONS['file-text']}</span><div class='n'>{len(shown)}</div><div class='l'>{esc(t.cap('world.tile_reports'))}</div></div>"
        f"<div class='tt-tile teal'><span class='tt-tile-ico'>{ICONS['virus']}</span><div class='n'>{len({a.disease_id for a in shown})}</div><div class='l'>{esc(t.cap('world.tile_diseases'))}</div></div>"
        f"<div class='tt-tile purple'><span class='tt-tile-ico'>{ICONS['world']}</span><div class='n'>{len(countries)}</div><div class='l'>{esc(t.cap('world.tile_countries'))}</div></div>"
        f"<div class='tt-tile teal'><span class='tt-tile-ico'>{ICONS['world']}</span><div class='n'>{len(regions)}</div><div class='l'>{esc(t('world.regions'))}</div></div>"
        f"<div class='tt-tile nf'><span class='tt-tile-ico'>{ICONS['map-pin']}</span><div class='n'>{precise}</div><div class='l'>{esc(t.cap('world.tile_precise'))}</div></div>"
        "</div>",
        unsafe_allow_html=True,
    )
    st.caption(t("world.report_counts"))
    from streamlit_folium import st_folium

    with st.container(border=True, key="card_world_map"):
        risk_layer = risk_layer_picker("world_layer", default="pf")
        risk_legend(risk_layer)
    st_folium(
        build_world_map(shown, ref, t, country_name=localized_country, today=today, risk_layer=risk_layer),
        height=620,
        use_container_width=True,
        returned_objects=[],
        key="world_map",
    )
    map_note(amr=True)
    ordered = sorted(shown, key=lambda a: a.published or date.min, reverse=True)
    rows = []
    for a in ordered:
        rows.append(
            {
                t("evidence.published"): a.published,
                t("world.col_disease"): t.disease(a.disease_id, a.disease_name or ""),
                t("evidence.place"): place_text(a),
                t("evidence.link"): a.url,
                t("evidence.status"): t.cap(f"status.{a.status}"),
                t("evidence.source"): SHORT_SOURCE.get(a.source, a.source_label),
                t("evidence.level"): a.severity or "—",
                t("world.source_updated"): a.source_updated,
                t("world.last_seen"): a.last_seen,
                t("world.reported_end"): a.ends,
            }
        )
    if rows:
        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            width="stretch",
            # Exactly as tall as the rows (no empty row at the bottom), scrolling after 12 rows.
            height=min(len(rows), 12) * 35 + 38,
            column_config={
                t("evidence.published"): st.column_config.DateColumn(format="YYYY-MM-DD", width=95),
                t("world.col_disease"): st.column_config.TextColumn(width=280),
                t("evidence.place"): st.column_config.TextColumn(width=270),
                t("evidence.link"): st.column_config.LinkColumn(display_text=t.cap("world.open"), width=70),
                t("evidence.status"): st.column_config.TextColumn(width=90),
                t("evidence.source"): st.column_config.TextColumn(width=75),
                t("evidence.level"): st.column_config.TextColumn(width=140),
                t("world.source_updated"): st.column_config.DateColumn(format="YYYY-MM-DD"),
                t("world.last_seen"): st.column_config.DateColumn(format="YYYY-MM-DD"),
                t("world.reported_end"): st.column_config.DateColumn(format="YYYY-MM-DD"),
            },
        )
        st.download_button(
            t("world.download_reports"),
            reports_csv(ordered),
            file_name="travel_triage_surveillance_reports.csv",
            mime="text/csv",
            icon=":material/download:",
            on_click="ignore",
            help=t("world.download_help"),
        )
    else:
        st.info(t("world.none"), icon=":material/info:")
    st.caption(t("evidence.level_note"))


# ---- overview: the surveillance home page (no patient) ------------------------------------------
# Every figure here is counted from the reports in the database; the weekly lines are
# counts by publication date. Nothing is estimated or invented.
def sparkline(values: list[int], colour: str = "#087F8C") -> str:
    """A small inline SVG line with a soft area under it."""
    if not values:
        return ""
    w, h, top = 120, 36, max(values) or 1
    step = w / max(len(values) - 1, 1)
    pts = [(i * step, h - 3 - (v / top) * (h - 8)) for i, v in enumerate(values)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"0,{h} {line} {w},{h}"
    lx, ly = pts[-1]
    return (
        f"<svg class='tt-spark' viewBox='0 0 {w} {h}' preserveAspectRatio='none' aria-hidden='true'>"
        f"<polygon points='{area}' fill='{colour}' opacity='.10'/>"
        f"<polyline points='{line}' fill='none' stroke='{colour}' stroke-width='2' stroke-linejoin='round'/>"
        f"<circle cx='{lx:.1f}' cy='{ly:.1f}' r='3' fill='{colour}'/></svg>"
    )


def weekly(reports: list, today: date, weeks: int, value) -> list[int]:
    """``value(reports of one week)`` for each of the last ``weeks`` weeks, oldest first."""
    out = []
    for w in range(weeks - 1, -1, -1):
        end = today - timedelta(days=7 * w)
        start = end - timedelta(days=7)
        out.append(value([a for a in reports if a.published and start < a.published <= end]))
    return out


def kpi(icon_name: str, value: str, label: str, foot: str, spark: str = "", tone: str = "teal") -> str:
    return (
        f"<div class='tt-kpi {tone}'><div class='tt-kpi-top'><span class='tt-kpi-ico'>{ICONS[icon_name]}</span>"
        f"<span class='tt-kpi-label'>{esc(label)}</span></div>"
        f"<div class='tt-kpi-body'><div class='tt-kpi-value'>{value}</div>{spark}</div>"
        f"<div class='tt-kpi-foot'>{foot}</div></div>"
    )


def place_text(a) -> str:
    first = a.places[0] if a.places else None
    if not first:
        return "—"
    text = first.display_label(localized_country, unknown="—", compact=True)
    return text + (f" +{len(a.places) - 1}" if len(a.places) > 1 else "")


def render_signals() -> None:
    with st.expander(t("signals.title"), icon=":material/fact_check:"):
        st.caption(t("signals.help"))
        try:
            signals = load_signals()
        except (OSError, ValueError):
            st.warning(t("signals.unavailable"))
            return
        if not signals:
            st.info(t("signals.empty"))
            return
        for signal in signals:
            with st.container(border=True):
                st.markdown(f"<strong>{esc(signal.title)}</strong>", unsafe_allow_html=True)
                st.text(
                    f"{signal.publisher} · {format_date(signal.published, locale=lang)} · "
                    f"{signal.place}, {localized_country(signal.country_code)}"
                )
                st.caption(t(f"signals.{signal.status}"))
                st.link_button(t("signals.open_source"), signal.source_url)
                if review := signal.review:
                    st.text(
                        t(
                            "signals.reviewed",
                            reviewer=review.reviewer,
                            date=format_date(review.reviewed_on, locale=lang),
                        )
                    )
                    st.text(review.rationale)
                    if review.evidence_url:
                        st.link_button(t("signals.open_evidence"), review.evidence_url)


def render_overview() -> None:
    from streamlit_folium import st_folium

    today = date.today()
    reports = filter_alerts(alerts)  # outbreak reports with a place; travel advice left out
    recent = [a for a in reports if a.published and a.published > today - timedelta(days=90)]
    active = [a for a in recent if a.status == "active"]
    map_reports = [a for a in recent if a.status in ("active", "unknown")]
    n30 = sum(1 for a in reports if a.published and a.published > today - timedelta(days=30))
    countries = {p.country_code for a in recent for p in a.places if p.country_code}
    fresh = sum(1 for s in statuses if s.freshness() == "fresh")
    dots = "".join(
        f"<span class='tt-dot {s.freshness()}' title='{attr(s.label)}: {attr(t('fresh.' + s.freshness()))}'></span>"
        for s in statuses
    )
    st.markdown(
        "<div class='tt-kpis'>"
        + kpi(
            "file-text",
            str(n30),
            t("ov.kpi_reports"),
            esc(t("ov.weekly")),
            sparkline(weekly(reports, today, 12, len)),
        )
        + kpi(
            "virus",
            str(len({a.disease_id for a in recent})),
            t("ov.kpi_diseases"),
            esc(t("ov.weekly")),
            sparkline(weekly(reports, today, 12, lambda xs: len({a.disease_id for a in xs})), "#102A43"),
            "navy",
        )
        + kpi(
            "world",
            str(len(countries)),
            t("ov.kpi_countries"),
            esc(t("ov.weekly")),
            sparkline(
                weekly(reports, today, 12, lambda xs: len({p.country_code for a in xs for p in a.places})),
                "#36B8A8",
            ),
            "aqua",
        )
        + kpi(
            "database",
            f"{fresh}<small>/{len(statuses)}</small>",
            t("ov.kpi_sources"),
            f"<span class='tt-kpi-dots'>{dots}</span>{esc(t('ov.sources_note'))}",
            tone="amber",
        )
        + "</div>",
        unsafe_allow_html=True,
    )

    st.caption(t("world.report_counts"))

    # ---- dark surveillance panel: the map and what it shows -------------------------------
    with st.container(key="dark_overview"):
        st.markdown(
            f"<div class='tt-dark-head'><div><h2>{esc(t('ov.map_title'))}</h2>"
            f"<p>{esc(t('ov.map_sub'))}</p></div>"
            f"<span class='tt-live'><span class='tt-live-dot'></span>{esc(t('ov.active', n=len(active)))}</span></div>",
            unsafe_allow_html=True,
        )
        m, side = st.columns([2.1, 1], gap="medium")
        with m:
            st_folium(
                build_world_map(map_reports, ref, t, country_name=localized_country, today=today, dark=True),
                height=500,
                use_container_width=True,
                returned_objects=[],
                key="overview_map",
            )
            legend = "".join(
                f"<span><i style='background:{AUTHORITY_COLOURS[k]}'></i>{esc(t.cap('authority.' + k))}</span>"
                for k in ("official_agency", "secondary", "news")
            )
            legend += f"<span><i class='tt-amr-key'></i>{esc(t('amr.legend_short'))}</span>"
            st.markdown(f"<div class='tt-dark-legend'>{legend}</div>", unsafe_allow_html=True)
        with side:
            counts: dict[str, int] = {}
            for a in recent:
                counts[a.disease_id] = counts.get(a.disease_id, 0) + 1
            top = sorted(counts.items(), key=lambda kv: -kv[1])[:7]
            most = top[0][1] if top else 1
            bars = "".join(
                f"<div class='tt-bar'><div class='tt-bar-l'><span>{esc(t.disease(d, ref.diseases[d].name if d in ref.diseases else d))}</span>"
                f"<b>{n}</b></div><div class='tt-bar-t'><div style='width:{100 * n / most:.0f}%'></div></div></div>"
                for d, n in top
            )
            by_publisher = Counter(a.source for a in recent)
            publishers = {a.source: a for a in recent}
            publisher_rows = "".join(
                f"<div class='tt-split-row'><i style='background:{AUTHORITY_COLOURS.get(publishers[source].source_authority, '#888')}'></i>"
                f"<span>{esc(SHORT_SOURCE.get(source, publishers[source].source_label))}</span><b>{n}</b></div>"
                for source, n in sorted(by_publisher.items(), key=lambda item: (-item[1], item[0]))
            )
            st.markdown(
                f"<div class='tt-dark-card'><div class='tt-dark-h'>{esc(t('ov.by_disease'))}</div>{bars or '—'}</div>"
                f"<div class='tt-dark-card'><div class='tt-dark-h'>{esc(t('ov.by_publisher'))}</div>"
                f"{publisher_rows or '—'}"
                f"<div class='tt-dark-note'>{esc(t('ov.publisher_note'))}</div></div>",
                unsafe_allow_html=True,
            )

    # ---- experimental outbreak intelligence ----
    render_intelligence(
        alerts,
        {
            code: localized_country(code)
            for code in {
                p.country_code.strip().upper()
                for alert in alerts
                for p in alert.places
                if p.country_code and p.country_code.strip()
            }
        },
        t,
        disease_names={code: disease.name for code, disease in ref.diseases.items()},
        alerts_ok=alerts_ok,
    )

    # ---- latest reports and the way into a patient assessment ------------------------------
    c1, c2 = st.columns([2.1, 1], gap="medium")
    with c1:
        section("activity-heartbeat", t("ov.latest"), "teal", "", t("ov.latest_hint"))
        rows = "".join(
            f"<a class='tt-feed-row' href='{attr(a.url)}' target='_blank' rel='noopener'>"
            f"<span class='tt-feed-date'>{a.published.strftime('%d %b') if a.published else '—'}</span>"
            f"<span class='tt-feed-dot' style='background:{AUTHORITY_COLOURS.get(a.source_authority, '#888')}'></span>"
            f"<span class='tt-feed-main'><b>{esc(t.disease(a.disease_id, a.disease_name or a.title))}</b><span>{esc(place_text(a))}</span></span>"
            f"<span class='tt-feed-src'>{esc(SHORT_SOURCE.get(a.source, a.source_label))}</span>"
            f"<span class='tt-feed-status {a.status}'>{esc(t.cap('status.' + a.status))}</span></a>"
            for a in sorted(recent, key=lambda a: a.published or date.min, reverse=True)[:8]
        )
        st.markdown(f"<div class='tt-feed'>{rows or esc(t('world.none'))}</div>", unsafe_allow_html=True)
    with c2:
        section("stethoscope", t("ov.cta_title"), "navy", "", "")
        with st.container(border=True, key="card_cta"):
            patient_art = art_url("route-check")
            if patient_art:
                st.markdown(
                    f"<div class='tt-cta-ill'><img src='{patient_art}' alt=''></div>",
                    unsafe_allow_html=True,
                )
            st.markdown(f"<div class='tt-cta-text'>{esc(t('ov.cta_text'))}</div>", unsafe_allow_html=True)
            st.button(
                t("ov.cta_assess"),
                type="primary",
                width="stretch",
                icon=":material/arrow_forward:",
                on_click=go_to,
                args=("assess",),
                key="ov_assess",
            )
            st.button(
                t("ov.cta_world"),
                width="stretch",
                icon=":material/public:",
                on_click=go_to,
                args=("world",),
                key="ov_world",
            )
            st.button(
                t("tour.start"),
                width="stretch",
                icon=":material/play_circle:",
                on_click=apply_tour_step,
                args=(0,),
                key="ov_tour",
            )


# ---- guided demo panel --------------------------------------------------------------------------------
def render_tour(n: int) -> None:
    total = len(TOUR_STEPS)
    dots = "".join(f"<span class='tt-dot-step{' on' if i <= n else ''}'></span>" for i in range(total))
    st.markdown(
        f"<div class='tt-tour'><div class='tt-tour-top'><span class='tt-tour-kicker'>"
        f"{esc(t('tour.kicker', n=n + 1, total=total))}</span><span class='tt-tour-dots'>{dots}</span></div>"
        f"<h3>{esc(t(f'tour.{n + 1}.title'))}</h3><p>{md_inline(t(f'tour.{n + 1}.body'))}</p></div>",
        unsafe_allow_html=True,
    )
    if n + 1 < total:
        st.button(
            t("tour.next"),
            on_click=apply_tour_step,
            args=(n + 1,),
            type="primary",
            width="stretch",
            icon=":material/arrow_forward:",
            key="tour_next",
        )
    b1, b2 = st.columns(2)
    b1.button(
        t("tour.back"),
        on_click=apply_tour_step,
        args=(n - 1,),
        disabled=n == 0,
        width="stretch",
        icon=":material/arrow_back:",
        key="tour_back",
    )
    b2.button(t("tour.end"), on_click=end_tour, width="stretch", icon=":material/close:", key="tour_end")


def scroll_to(anchor: str) -> None:
    """Scroll the page to an element (used by the guided demo)."""
    js = (
        "<script>setTimeout(function(){var el=window.parent.document.getElementById("
        f"{anchor!r});if(el){{el.scrollIntoView({{behavior:'smooth',block:'start'}});}}}},600);</script>"
    )
    if hasattr(st, "iframe"):  # Streamlit >= 1.5x
        st.iframe(js, height=1)
    else:
        import streamlit.components.v1 as components

        components.html(js, height=0)


# The guided demo lives in the sidebar, so its text stays visible while the page scrolls.
with tour_box:
    if st.session_state.tour_step is None:
        st.caption(t("tour.sidebar_text"))
        st.button(
            t("tour.start"),
            on_click=apply_tour_step,
            args=(0,),
            type="primary",
            width="stretch",
            icon=":material/play_circle:",
            key="tour_start",
        )
    else:
        render_tour(st.session_state.tour_step)

if st.session_state.view == "overview":
    render_overview()
    render_signals()
    with st.expander(t("map.sources"), icon=":material/satellite_alt:"):
        st.caption(t("sidebar.schedule"))
        st.markdown(source_table(statuses, t), unsafe_allow_html=True)
    footer()
    st.stop()
if st.session_state.view == "world":
    render_world()
    footer()
    st.stop()


def req(label: str) -> str:
    """Label of a required field."""
    return f"{label} *"


# ---- progress through the form: four steps, each a link to its section ------------------------------
# A step turns green when its required answers are complete, shows how many are left while the form
# is being filled in, and turns red only when "Assess risk" found answers missing in it.
STEP_CODES = {
    1: {"age", "sex", "pregnant", "symptoms", "onset"},
    2: {
        "route_country",
        "route",
        "route_kind",
        "route_dates",
        "route_order",
        "left_airport",
        "transits_asked",
    },
    3: {"vaccines_asked", "prophylaxis", "exposures_asked"},
}
STEPS = (
    (1, "patient.header", "tt-patient"),
    (2, "route.header", "tt-travel"),
    (3, "history.header", "tt-prevention"),
    (4, "form.assess_header", "tt-assess"),
)


def stepper_html(live_missing: list[str]) -> str:
    """``live_missing``: the required answers the form is missing right now. Before "Assess risk"
    a step shows how many answers it still needs, in neutral grey; after it, missing answers
    turn the step red."""
    done_all = st.session_state.submitted is not None
    checked = [code for code, _ in st.session_state.problems]
    missing = checked or live_missing
    items = []
    for n, title, anchor in STEPS:
        if n in STEP_CODES:
            k = sum(1 for c in missing if c in STEP_CODES[n])
        else:  # the assessment step
            k = 0 if done_all else None
        if done_all or k == 0:
            state, note = "done", t("step.done")
        elif k is None:
            ready = not live_missing
            state, note = ("current" if ready else "todo"), t("step.ready" if ready else "step.todo")
        elif checked:
            state, note = "error", t("step.missing", n=k)
        else:
            state, note = "todo", t("step.left", n=k)
        mark = "&#10003;" if state == "done" else "!" if state == "error" else str(n)
        items.append(
            f"<a class='tt-stepi {state}' href='#{anchor}'><span class='tt-stepi-n'>{mark}</span>"
            f"<span class='tt-stepi-t'><b>{esc(t(title))}</b><span>{esc(note)}</span></span></a>"
        )
    return f"<nav class='tt-stepper'>{''.join(items)}</nav>"


def case_summary_html(p: Patient) -> str:
    """The case as it was assessed: who, since when, and the route as a timeline."""
    who = [t("case.age", n=p.age) if p.age is not None else None, t(f"sex.{p.sex}") if p.sex else None]
    if p.pregnant:
        who.append(t.cap("case.pregnant"))
    symptoms = "".join(
        f"<span class='tt-case-chip'>{esc(t.label('symptom', s, ref.symptoms[s].label if s in ref.symptoms else s))}</span>"
        for s in p.symptoms
    )
    stops = []
    for i, s in enumerate(p.route, start=1):
        kind = "transit" if s.kind == StopKind.TRANSIT else "stay"
        place = s.place or localized_country(s.country_code)
        country = localized_country(s.country_code)
        where = place if place == country else f"{place}, {country}"
        dates = f"{s.arrived.strftime('%d %b') if s.arrived else '?'} – {s.left.strftime('%d %b %Y') if s.left else '?'}"
        stops.append(
            f"<li class='{kind}'><span class='tt-tl-n'>{i}</span><div><b>{esc(where)}</b>"
            f"<span>{esc(t.cap('route.' + kind))} · {esc(dates)}</span></div></li>"
        )
    last_left = max((s.left for s in p.route if s.left), default=None)
    gap = (
        f"<div class='tt-case-gap'>{icon('calendar-time')}<span>{md_inline(t('case.gap', n=(p.onset - last_left).days))}</span></div>"
        if p.onset and last_left and p.onset >= last_left
        else ""
    )
    onset = p.onset.strftime("%d %b %Y") if p.onset else "—"

    def vocab_label(kind: str, value: str) -> str:
        opt = {"vaccine": ref.vaccines, "exposure": ref.exposures}[kind].get(value)
        return t.label(kind, value, opt.label if opt else value)

    none = t.cap("note.none_recorded")
    facts = [
        (t("patient.history"), p.medical_history or none),
        (t("note.other_symptoms"), p.other_symptoms or none),
        (t("note.vaccines"), ", ".join(vocab_label("vaccine", v) for v in p.vaccines) or none),
        (t("history.prophylaxis"), t("prophylaxis." + p.malaria_prophylaxis)),
        (t("note.exposures"), ", ".join(vocab_label("exposure", x) for x in p.exposures) or none),
    ]
    if p.free_text:
        facts.append((t("freetext.added"), "; ".join(free_text_label(f, t, ref) for f in p.free_text)))
    facts_html = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in facts)
    return (
        f"<div class='tt-case'><div class='tt-case-row'><span class='tt-case-ico'>{ICONS['user']}</span>"
        f"<div><b>{esc(' · '.join(x for x in who if x))}</b><span>{esc(t('case.onset', date=onset))}</span></div></div>"
        f"<div class='tt-case-chips'>{symptoms}</div>"
        f"<div class='tt-case-h'>{esc(t('route.header'))}</div><ol class='tt-timeline'>{''.join(stops)}</ol>{gap}"
        f"<dl class='tt-case-facts'>{facts_html}</dl></div>"
    )


stepper_slot = st.empty()  # drawn once the answers to "Assess risk" are known (below)

# Two panes. Before an assessment (or while editing): the form on the left, guidance on the right.
# With results: the case as assessed and the GP record on the left (40%), the Travel Triage Card on
# the right (about 60%). Narrow screens stack them.
showing_card = st.session_state.submitted is not None and not st.session_state.editing
left, right = st.columns([1, 1.4] if showing_card else [1.35, 1], gap="large")

with left:
    if showing_card:
        # The form stays on the page (so every answer is kept) but out of view; the summary
        # below shows everything that was entered, and "Edit" brings the form back.
        st.markdown("<style>.st-key-intake_wrap { display: none; }</style>", unsafe_allow_html=True)
        section("user", t("case.title"), "navy", "", t("case.hint"), anchor="tt-case")
        # First thing in the pane, so it is in view as soon as the results appear.
        st.button(
            t("case.edit"),
            key="edit_case",
            type="primary",
            icon=":material/edit:",
            on_click=lambda: st.session_state.update(editing=True),
            width="stretch",
        )
        st.markdown(case_summary_html(st.session_state.submitted), unsafe_allow_html=True)
    intake_wrap = st.container(key="intake_wrap")

# ---- the travel table ---------------------------------------------------------------------------------
# One row per place. Type has no default and "Left airport?" follows it (see route_table.py), and
# a quick search above the table adds a town, region or country with one pick.


def place_option_label(option: PlaceOption) -> str:
    precision = t.cap(f"route.precision.{option.kind}")
    return f"{option.name} ({option.where}) · {precision}" if option.where else f"{option.name} · {precision}"


def search_places(term: str) -> list[tuple[str, PlaceOption]]:
    """Search the local gazetteer only: what is typed here never leaves the server."""
    return [(place_option_label(o), o) for o in gaz.search(term, lang)]


def on_quick_place(option) -> None:
    """Add the place picked in the quick search as a new row, keeping every edit in the table."""
    if not isinstance(option, PlaceOption):
        return
    current = route_table.apply_editor_changes(
        st.session_state.route_df, st.session_state.get(f"route_editor_{st.session_state.route_version}")
    )
    st.session_state.route_df = route_table.append_place(route_table.normalise(current), option)
    st.session_state.route_version += 1


def precision_html(table: pd.DataFrame) -> str:
    """How precisely each row will be placed on the map, read from the local gazetteer.

    A row with only a country matches alerts for the whole country, so it is marked for the
    clinician to add a town or region when the patient knows one.
    """
    items = []
    for _, r in table.iterrows():
        code = gaz.country_code(r.get("country"), lang)
        if not code:
            continue
        place = r.get("place") if isinstance(r.get("place"), str) else ""
        country = localized_country(code)
        hit = gaz.find(code, place) if place.strip() else None
        if hit:
            kind = hit.kind if hit.kind in ("city", "admin1") else "site"
            items.append(
                f"<li><b>{esc(place.strip())}</b>, {esc(country)}: {esc(t('route.precision.' + kind))}</li>"
            )
        elif place.strip():
            items.append(
                f"<li class='warn'><b>{esc(place.strip())}</b>, {esc(country)}: "
                f"{esc(t('route.precision_not_found'))}</li>"
            )
        else:
            items.append(
                f"<li class='warn'><b>{esc(country)}</b>: {esc(t('route.precision.country'))}. "
                f"{esc(t('route.precision_add_place'))}</li>"
            )
    if not items:
        return ""
    return (
        f"<div class='tt-precision'><span>{esc(t('route.precision_title'))}</span>"
        f"<ul>{''.join(items)}</ul></div>"
    )


def travel_table() -> pd.DataFrame:
    """The quick place search, the table and the map precision of each row. Returns the table."""
    # The label is drawn by the page, not inside the search box, so it uses the page's fonts.
    st.markdown(
        f"<div class='tt-search-label'>{esc(t('route.search_label'))}</div>",
        unsafe_allow_html=True,
        help=t("route.search_help"),
    )
    st_searchbox(
        search_places,
        key="place_search",
        placeholder=t("route.search_placeholder"),
        clear_on_submit=True,
        submit_function=on_quick_place,
        rerun_scope="fragment",
        debounce=200,
    )
    # A changed Type changes what "Left airport?" should hold: fix the row before drawing the
    # table (a new table widget, so the fixed values show), with every other edit kept.
    current = route_table.apply_editor_changes(
        st.session_state.route_df, st.session_state.get(f"route_editor_{st.session_state.route_version}")
    )
    if route_table.needs_fix(current):
        st.session_state.route_df = route_table.normalise(current)
        st.session_state.route_version += 1
    route_df = st.session_state.route_df.copy()
    route_df["country"] = route_df["country"].map(lambda value: gaz.country_code(value, lang))
    airport_labels = {
        route_table.AIRPORT_NA: t("route.airport_na"),
        route_table.AIRPORT_ASK: t("route.airport_ask"),
        "yes": t("yesno.yes"),
        "no": t("yesno.no"),
    }
    edited = st.data_editor(
        route_df,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=f"route_editor_{st.session_state.route_version}",
        column_config={
            "country": st.column_config.SelectboxColumn(
                req(t("route.country")),
                options=[code for code, _ in gaz.country_options(lang)],
                format_func=localized_country,
                width="medium",
            ),
            "place": st.column_config.TextColumn(
                t("route.place"), width="medium", max_chars=100, default="", help=t("route.place_help")
            ),
            "kind": st.column_config.SelectboxColumn(
                req(t("route.kind")),
                options=route_table.KIND_OPTIONS,
                default=route_table.KIND_UNSET,
                help=t("route.kind_help"),
                format_func=lambda v: t.cap(
                    "route.kind_choose" if v == route_table.KIND_UNSET else f"route.{v}"
                ),
            ),
            "arrived": st.column_config.DateColumn(req(t("route.arrived")), format="DD/MM/YYYY"),
            "left": st.column_config.DateColumn(req(t("route.left")), format="DD/MM/YYYY"),
            "left_airport": st.column_config.SelectboxColumn(
                req(t("route.left_airport")),
                options=route_table.AIRPORT_OPTIONS,
                default=route_table.AIRPORT_NA,
                help=t("route.left_airport_help"),
                format_func=lambda v: airport_labels.get(v, v),
            ),
        },
    )
    # The table as the server last received it: what "Assess risk" reads, and the table's
    # starting point when the clinician comes back from another view (see keep_route_table).
    st.session_state.route_last = edited.reset_index(drop=True)
    summary = precision_html(edited)
    if summary:
        st.markdown(summary, unsafe_allow_html=True)
    return edited


@st.fragment
def intake() -> None:
    """The intake form. Nothing is assessed until "Assess risk" is pressed.

    It is a fragment rather than an ``st.form``: an answer reruns only this part of the page,
    so the travel table can react while it is filled in (quick place search, the "Left
    airport?" cell following the Type, the map precision of each row), and the results pane
    is not redrawn on every keystroke.
    """
    with st.container(key="intake_form"):
        # ---- 1. patient ----------------------------------------------------------------------
        section("user", t("patient.header"), "navy", "1", t("app.privacy_short"), anchor="tt-patient")
        with st.container(border=True, key="card_patient"):
            c1, c2, c3 = st.columns([1, 1, 1.4])
            c1.number_input(req(t("patient.age")), min_value=0, max_value=120, step=1, key="age")
            c2.selectbox(
                req(t("patient.sex")),
                ["female", "male", "unknown"],
                key="sex",
                placeholder=t("form.choose"),
                format_func=lambda v: t(f"sex.{v}"),
            )
            c3.radio(
                t("patient.pregnant"),
                [None, True, False],
                key="pregnant",
                horizontal=True,
                help=t("patient.pregnant_help"),
                format_func=lambda v: t({None: "yesno.unknown", True: "yesno.yes", False: "yesno.no"}[v]),
            )
            c1, c2 = st.columns([2, 1])
            c1.multiselect(
                req(t("patient.symptoms")),
                list(ref.symptoms),
                key="symptoms",
                placeholder=t("form.choose"),
                format_func=lambda s: t.label("symptom", s, ref.symptoms[s].label),
            )
            c2.date_input(
                req(t("patient.onset")), key="onset", value=None, max_value=date.today(), format="DD/MM/YYYY"
            )
            c1, c2 = st.columns(2)
            c1.text_area(
                t("patient.history"), key="history", help=t("patient.history_help"), height=100, max_chars=500
            )
            c2.text_area(
                t("patient.other_symptoms"),
                key="other_symptoms",
                help=t("patient.other_symptoms_help"),
                height=100,
                max_chars=500,
            )

        # ---- 2. travel ------------------------------------------------------------------------
        section("plane", t("route.header"), "teal", "2", t("route.help"), anchor="tt-travel")
        with st.container(border=True, key="card_travel"):
            travel_table()
            st.checkbox(req(t("route.transits_asked")), key="transits_asked")

        # ---- 3. prevention and exposures ----------------------------------------------------------
        section("shield-check", t("history.header"), "green", "3", anchor="tt-prevention")
        with st.container(border=True, key="card_prevention"):
            c1, c2 = st.columns(2)
            with c1:
                st.multiselect(
                    t("history.vaccines"),
                    list(ref.vaccines),
                    key="vaccines",
                    placeholder=t("form.choose_none_ok"),
                    format_func=lambda v: t.label("vaccine", v, ref.vaccines[v].label),
                )
                st.checkbox(req(t("history.vaccines_asked")), key="vaccines_asked")
                st.radio(
                    req(t("history.prophylaxis")),
                    ["yes", "no", "unknown"],
                    key="prophylaxis",
                    horizontal=True,
                    index=None,
                    format_func=lambda v: t(f"prophylaxis.{v}"),
                )
            with c2:
                st.multiselect(
                    t("history.exposures"),
                    list(ref.exposures),
                    key="exposures",
                    placeholder=t("form.choose_none_ok"),
                    format_func=lambda v: t.label("exposure", v, ref.exposures[v].label),
                )
                st.checkbox(req(t("history.exposures_asked")), key="exposures_asked")

        # ---- 4. risk assessment: the note sits above a full-width button, so the label never
        # gets cut off on narrow screens.
        section(
            "activity-heartbeat",
            t("form.assess_header"),
            "navy",
            "4",
            t("form.required_note"),
            anchor="tt-assess",
        )
        if st.button(
            t("form.submit"), type="primary", width="stretch", icon=":material/fact_check:", key="assess"
        ):
            st.session_state.assess_pressed = True
            st.rerun()  # the whole page: results, stepper and errors


with intake_wrap:
    intake()

# ---- on "Assess risk": check required fields, then keep the patient in session memory only ---------
pressed = st.session_state.pop("assess_pressed", False)
edited = st.session_state.route_last


def read_form(table: pd.DataFrame) -> tuple[Patient, list]:
    """The patient as the form currently holds it, and the required answers still missing."""
    route = route_from_table(table)
    no_country = sum(
        1
        for _, r in table.iterrows()
        if not gaz.country_code(r.get("country"), lang)
        and any(not pd.isna(r.get(c)) and r.get(c) not in ("", None) for c in ("place", "arrived", "left"))
    )
    no_kind = [
        (r.get("place") if isinstance(r.get("place"), str) else "").strip() or localized_country(code)
        for _, r in table.iterrows()
        if (code := gaz.country_code(r.get("country"), lang))
        and route_table.parse_kind(r.get("kind")) is None
    ]
    sex = st.session_state.sex
    patient = Patient(
        age=st.session_state.age,
        sex=sex or "unknown",
        pregnant=st.session_state.pregnant if sex == "female" else None,
        medical_history=st.session_state.history,
        symptoms=list(st.session_state.symptoms),
        other_symptoms=st.session_state.other_symptoms,
        onset=st.session_state.onset,
        route=route,
        transits_asked=st.session_state.transits_asked,
        vaccines=list(st.session_state.vaccines),
        vaccines_asked=st.session_state.vaccines_asked,
        malaria_prophylaxis=st.session_state.prophylaxis or "unknown",
        exposures=list(st.session_state.exposures),
        exposures_asked=st.session_state.exposures_asked,
        seen_on=st.session_state.seen_on,
        record=load_record(st.session_state.get("gp_record") or "", st.session_state.seen_on),
    )
    # Free-text findings the clinician added. One that fills a form field counts only while the
    # form still says it (unticking the symptom removes it); medicines and results have no field.
    added = st.session_state.get("ft_added", set())
    chosen = [
        f
        for f in freetext.extract_patient(patient, ref.settings.get("host"))
        if f.key in added
        and not f.negated
        and (f.kind in freetext.RECORD_KINDS or freetext.reflected(patient, f))
    ]
    patient = freetext.apply(patient, chosen)
    problems = form_problems(
        patient,
        sex_chosen=sex is not None,
        prophylaxis_chosen=st.session_state.prophylaxis is not None,
        rows_without_country=no_country,
        rows_without_kind=no_kind,
        stop_name=lambda s: s.place or localized_country(s.country_code),
    )
    return patient, problems


def submit_intake(table: pd.DataFrame) -> bool:
    patient, problems = read_form(table)
    st.session_state.update(tour_step=None, problems=problems, submitted=None if problems else patient)
    if not problems:
        st.session_state.update(editing=False, scroll_to="tt-results")
    return not problems


def transit_outcome_changes(before: Patient, after: Patient) -> list[tuple]:
    def outcomes(patient):
        assessment = assess(patient, alerts, ref, margin_days=margin)
        return {d.disease.id: (d.category, d.tier) for d in assessment.diseases}

    old, new = outcomes(before), outcomes(after)
    default = ("no_match", None)
    changes = []
    for disease_id in dict.fromkeys([*new, *old]):
        prior, current = old.get(disease_id, default), new.get(disease_id, default)
        if prior != current:
            changes.append((disease_id, prior, current))
    return changes


def inline_transit_form(table: pd.DataFrame, *, review: bool = False) -> None:
    """Answer transit gaps or revise known transit answers using the same intake validation."""
    edited_route = table.reset_index(drop=True)
    stops = []
    for position, row in edited_route.iterrows():
        if row.get("kind") != "transit":
            continue
        code = gaz.country_code(row.get("country"), lang)
        if not code:
            continue
        value = row.get("left_airport")
        answer = value if isinstance(value, str) and value in ("yes", "no") else "unknown"
        place = row.get("place")
        label = place.strip() if isinstance(place, str) and place.strip() else localized_country(code)
        stops.append((position, label, answer))
    names = Counter(label.casefold() for _, label, _ in stops)
    stops = [
        (
            position,
            t("transit.inline_stop", place=label, n=position + 1) if names[label.casefold()] > 1 else label,
            answer,
        )
        for position, label, answer in stops
        if review or answer == "unknown"
    ]
    if not stops:
        return

    with st.container(key="inline_transit_followup"), st.form("inline_transits", enter_to_submit=False):
        answers = {
            position: st.radio(
                t("transit.inline_question", stop=label),
                ["yes", "no", "unknown"],
                index=["yes", "no", "unknown"].index(answer),
                format_func=lambda v: t("transit.inline_unknown" if v == "unknown" else f"yesno.{v}"),
                horizontal=True,
                key=f"inline_transit_{st.session_state.route_version}_{position}",
            )
            for position, label, answer in stops
        }
        apply = st.form_submit_button(t("transit.inline_apply"), key="apply_inline_transits", type="primary")
    if not apply:
        return

    previous = st.session_state.submitted
    changed = [(label, answers[pos]) for pos, label, answer in stops if answers[pos] != answer]
    if review and not changed:
        st.caption(t("transit.inline_no_change"))
        return
    updated = edited_route.copy()
    for position, answer in answers.items():
        updated.at[position, "left_airport"] = route_table.AIRPORT_ASK if answer == "unknown" else answer
    st.session_state.update(route_df=updated, route_last=updated)
    st.session_state.route_version += 1
    complete = submit_intake(updated)
    changes = transit_outcome_changes(previous, st.session_state.submitted) if complete and previous else None
    st.session_state.transit_feedback = {"answers": changed, "changes": changes}
    if not complete:
        st.session_state.scroll_to = "tt-errors-box"
    st.rerun()


def inline_transit_feedback() -> None:
    feedback = st.session_state.get("transit_feedback")
    if feedback is None:
        return
    st.success(t("transit.inline_done"))
    for stop, answer in feedback["answers"]:
        if answer == "no":
            st.caption(t("reason.airside_transit_note", stop=stop))
        else:
            answer_label = t("transit.inline_unknown" if answer == "unknown" else f"yesno.{answer}")
            st.caption(t("transit.inline_answer", stop=stop, answer=answer_label))
    changes = feedback["changes"]
    if changes is None:
        return

    def outcome_text(outcome: tuple[str, int | None]) -> str:
        category, tier = outcome
        label = t(f"category.{category}")
        return f"{label} · {t(f'tier.{tier}').partition(' · ')[0]}" if tier is not None else label

    if changes:
        rows = "".join(
            f"<li>{esc(t.disease(disease_id, ref.diseases[disease_id].name))}: "
            f"{esc(outcome_text(old))} → {esc(outcome_text(new))}</li>"
            for disease_id, old, new in changes
        )
        st.markdown(f"<ul>{rows}</ul>", unsafe_allow_html=True)
    else:
        st.caption(t("transit.inline_same_results"))


def _pick_key(f) -> str:
    return "ft_pick_" + re.sub(r"[^a-z0-9_]+", "_", f.key)


def on_add_free_text(found: list) -> None:
    """Add the ticked free-text findings to the form, then assess again."""
    picked = [f for f in found if st.session_state.get(_pick_key(f), True)]
    st.session_state.ft_added = set(st.session_state.ft_added) | {f.key for f in picked}
    ss = st.session_state
    for f in picked:
        if f.kind == "symptom" and f.value not in ss.symptoms:
            ss.symptoms = [*ss.symptoms, f.value]
        elif f.kind == "exposure" and f.value not in ss.exposures:
            ss.exposures = [*ss.exposures, f.value]
        elif f.kind == "vaccine":
            if f.value not in ss.vaccines:
                ss.vaccines = [*ss.vaccines, f.value]
            ss.vaccines_asked = True
        elif f.kind == "no_vaccines":
            ss.vaccines_asked = True
        elif f.kind == "prophylaxis":
            ss.prophylaxis = f.value
        elif f.kind == "pregnancy" and ss.sex == "female":
            ss.pregnant = f.value == "yes"
    ss.ft_reassess = True


def on_keep_free_text(found: list) -> None:
    st.session_state.ft_kept = set(st.session_state.ft_kept) | {f.key for f in found}


def _md_text(text: str) -> str:
    """Plain text inside a Streamlit widget label (which reads Markdown)."""
    return re.sub(r"([\\`*_{}\[\]<>()#+!|~:$-])", r"\\\1", text)


def free_text_panel(p: Patient) -> None:
    """What the free-text reader found and the form does not say yet, for the clinician to add
    with one click. Nothing here changes a result until it is added; negated phrases are listed
    too, so the clinician can see how the text was read."""
    found = freetext.extract_patient(p, ref.settings.get("host"))
    new = freetext.suggestions(p, found, st.session_state.ft_kept)
    absent = [f for f in found if f.negated]
    kept = [f for f in found if f.key in st.session_state.ft_kept and not freetext.reflected(p, f)]
    if not (new or absent or kept):
        return
    with st.container(border=True, key="ft_panel"):
        count = f"<span class='tt-ft-n'>{len(new)}</span>" if new else ""
        st.markdown(
            f"<div class='tt-ft-head'><span class='tt-ft-ico'>{ICONS['file-text']}</span>"
            f"<div><b>{esc(t('freetext.title'))}</b>{count}<span>{esc(t('freetext.hint'))}</span></div></div>",
            unsafe_allow_html=True,
        )
        if new:
            with st.form("ft_form", border=False, enter_to_submit=False):
                for f in new:
                    kind, what = free_text_parts(f, t, ref)
                    st.checkbox(
                        f":gray-badge[{_md_text(kind)}] **{_md_text(what)}** :gray[“{_md_text(f.phrase)}”]",
                        value=True,
                        key=_pick_key(f),
                    )
                with st.container(horizontal=True, gap="small", key="ft_actions"):
                    st.form_submit_button(
                        t("freetext.add"),
                        type="primary",
                        icon=":material/playlist_add_check:",
                        on_click=on_add_free_text,
                        args=(new,),
                    )
                    st.form_submit_button(
                        t("freetext.keep"),
                        key="ft_keep",
                        type="tertiary",
                        on_click=on_keep_free_text,
                        args=(new,),
                    )
        rows = []
        for title, items in ((t("freetext.absent"), absent), (t("freetext.kept"), kept)):
            if items:
                parts = (free_text_parts(f, t, ref)[1] + f" (“{f.phrase}”)" for f in items)
                rows.append(f"<div><b>{esc(title)}:</b> {esc('; '.join(parts))}</div>")
        if rows:
            st.markdown(f"<div class='tt-ft-sub'>{''.join(rows)}</div>", unsafe_allow_html=True)


if pressed or st.session_state.pop("ft_reassess", False):
    st.session_state.transit_feedback = None
    if submit_intake(edited):
        # Draw again at the result widths.
        st.rerun()

patient: Patient | None = st.session_state.submitted
problems = st.session_state.problems
stepper_slot.markdown(stepper_html([c for c, _ in read_form(edited)[1]]), unsafe_allow_html=True)

if problems:
    with left:
        st.markdown(
            f"<div class='tt-errors' id='tt-errors-box'><div class='tt-errors-head'>{icon('alert-triangle')}"
            f"{esc(t('form.errors_title', n=len(problems)))}</div><ul>"
            + "".join(f"<li>{esc(t('form.err.' + code, **params))}</li>" for code, params in problems)
            + "</ul></div>",
            unsafe_allow_html=True,
        )
        if st.session_state.get("transit_feedback") is not None:
            st.info(t("transit.inline_pending"))
        if any(code == "left_airport" for code, _ in problems):
            inline_transit_form(edited)

if patient is not None:
    # ---- run the engine (in memory only; nothing is stored or logged) --------------------------------
    if lang not in ("en", "es"):
        st.warning(t("translation.review"))
    assessment = assess(patient, alerts, ref, margin_days=margin, country_name=localized_country)
    fus = follow_ups(patient, assessment, ref, country_name=localized_country)
    high, low, nf = (assessment.by_level(lv) for lv in (Level.HIGH, Level.LOW, Level.NOT_FLAGGED))
    # The brief's tiers: (record / medication checks, disease cards) for each.
    # 1 = immediate action, 2 = consider in the differential, 3 = routine / low likelihood.
    tiers = {
        n: ([h for h in assessment.host_alerts if h.tier == n], [d for d in high + low if d.tier == n])
        for n in (1, 2, 3)
    }


with left:
    # ---- the linked GP record (synthetic FHIR), read automatically: left pane, under the intake -----
    gp_record = load_record(st.session_state.get("gp_record") or "", st.session_state.seen_on)
    if gp_record is not None:
        section("file-text", t("gp.title"), "indigo", "", t("gp.hint"), anchor="tt-gp")
        cited = cited_record_items(assessment.host_alerts) if patient is not None else {}
        st.markdown(gp_record_html(gp_record, t, cited), unsafe_allow_html=True)

with right:
    if patient is None:
        # ---- before assessment: how to use the page, and what to ask ----------------------------
        section("clipboard-check", t("guide.title"), "navy", "")
        steps = "".join(
            f"<li><span class='tt-step'>{n}</span><div><b>{esc(t(f'guide.step{n}'))}</b>"
            f"<br><span>{esc(t(f'guide.step{n}_text'))}</span></div></li>"
            for n in (1, 2, 3)
        )
        checks = "".join(
            f"<li>{icon('circle-check')}<span>{esc(t(f'guide.ask{n}'))}</span></li>" for n in (1, 2, 3, 4, 5)
        )
        st.markdown(
            f"<div class='tt-guide'><ol class='tt-steps'>{steps}</ol>"
            f"<div class='tt-guide-sub'>{esc(t('guide.ask_title'))}</div><ul class='tt-checks'>{checks}</ul></div>",
            unsafe_allow_html=True,
        )


@st.dialog(t("timeline.title"), width=1300)
def timeline_dialog(rows) -> None:
    """Every timeline row, Tier 3 included, as a wide table in a window."""
    st.caption(t("timeline.hint"))
    with st.container(key="timeline_full"):
        st.markdown(timeline_html(rows, t, esc), unsafe_allow_html=True)


if patient is not None:

    def tier_head(n: int) -> str:
        host_items, items = tiers[n]
        return (
            f"<div class='tt-group tier{n}' id='tt-tier{n}'>{esc(t(f'tier.{n}.title'))}"
            f"<span class='tt-group-n'>{len(host_items) + len(items)}</span></div>"
            f"<div class='tt-host-hint'>{esc(t(f'tier.{n}.hint'))}</div>"
        )

    # ---- the Travel Triage Card: the right pane, next to the intake and the GP record ---------------
    with right, st.container(key="triage_card"):
        # ---- 5. the case as assessed, and the results at a glance ----------------------------------
        section("stethoscope", t("card.title"), "navy", "5", t("assess.header_hint"), anchor="tt-results")
        inline_transit_feedback()
        free_text_panel(patient)
        st.markdown(
            "<div class='tt-tiles three'>"
            + "".join(tier_tile(n, len(tiers[n][0]) + len(tiers[n][1])) for n in (1, 2, 3))
            + "</div>",
            unsafe_allow_html=True,
        )
        if not showing_card:  # while the form is open again, the case as assessed stays in view here
            st.markdown(case_summary_html(patient), unsafe_allow_html=True)
        # Two standing reminders, always in view (clinical advice, 3 Dec 2026): one result
        # does not end the search, and travel does not rule out common infections.
        st.markdown(
            "<div class='tt-remind'>"
            + "".join(
                f"<div>{icon('info-circle')}<span>{esc(t(k))}</span></div>"
                for k in ("assess.positive_not_exclusive", "assess.common_causes")
            )
            + "</div>",
            unsafe_allow_html=True,
        )

        # ---- what to do today ------------------------------------------------------------------------
        flags = [d for d in high if d.act_today]
        # Same-day actions that are not a disease card of their own: the viral
        # haemorrhagic fever screen and fixed medication-safety notes (e.g. no NSAIDs).
        actions = []
        hs = assessment.hcid_screen
        for h in assessment.host_alerts:
            if h.priority == "immediate":
                # Short form; the full text and its audit trail are in Tier 1 below.
                actions.append(f"<li><b>{esc(t('host.short.' + h.rule, **h.params))}</b></li>")
        for code in dict.fromkeys(c for d in high for c in d.safety):
            names = ", ".join(t.disease_field(d.disease, "name") for d in high if code in d.safety)
            actions.append(f"<li><b>{esc(names)}</b>: {esc(t('safety.' + code))}</li>")
        for d in flags:
            # What to do for the patient's sake (test, call); isolation is answered once, above.
            what = t.disease_field(d.disease, "red_flag") or (
                t("assess.tests") + ": " + t.disease_field(d.disease, "suggested_tests")
            )
            call = f" <b>{esc(t('assess.call_id'))}</b>" if d.call_id_now else ""
            actions.append(f"<li><b>{esc(t.disease_field(d.disease, 'name'))}</b>: {esc(what)}.{call}</li>")
        if flags or actions or hs is not None:
            # Two separate questions (clinical advice, 3 Dec 2026): could this kill the patient
            # (the list), and must the patient be isolated (one answer for the patient, here).
            isolating = [d for d in flags if d.isolate]
            if hs is not None and hs.isolate_now:
                chip = isolation_chip(True, t, now=True)
                text = t("assess.hcid_isolate") + " " + t("assess.isolation_why", criteria=list(hs.met))
            elif isolating:
                names = ", ".join(t.disease_field(d.disease, "name") for d in isolating)
                chip, text = isolation_chip(True, t, now=True), t("assess.isolate_diseases", diseases=names)
            elif hs is not None:
                chip = f"<span class='tt-iso-pending'>{esc(t('assess.isolation_chip_pending'))}</span>"
                text = t("assess.isolation_pending")
            else:
                chip = f"<span class='tt-noiso'>{esc(t('assess.isolation_chip_no'))}</span>"
                text = t("assess.isolation_not_needed")
            iso_row = (
                f"<div class='tt-iso-row'><div class='tt-iso-label'>{esc(t('assess.isolation_label'))}</div>"
                f"<div class='tt-iso-body'>{chip}<span>{esc(text)}</span></div></div>"
            )
            act_row = (
                f"<div class='tt-iso-row'><div class='tt-iso-label'>{esc(t('assess.act_list'))}</div>"
                f"<div class='tt-iso-body'><ul>{''.join(actions)}</ul></div></div>"
                if actions
                else ""
            )
            st.markdown(
                f"<div class='tt-redflags'><div class='tt-errors-head'>{icon('alert-triangle')}"
                f"{esc(t('assess.red_flags'))}</div><div class='tt-act-help'>{esc(t('act_today.help'))}</div>"
                + iso_row
                + act_row
                + "</div>",
                unsafe_allow_html=True,
            )
        if not high:
            st.success(t("assess.none_high"), icon=":material/check_circle:")

        # ---- travel and incubation timeline ------------------------------------------------------
        # In the card: the travel dates and the rows that matter most (Tier 1 and 2). Every row,
        # Tier 3 included, opens in a wide window from the button (Daniela, 4 Dec 2026: the full
        # list in the page was too long and the key rows got lost).
        rows = timeline_rows(patient, assessment)
        if patient.route or rows:
            section(
                "calendar-time",
                t("timeline.title"),
                "teal",
                "",
                t("timeline.hint") if rows else "",
                anchor="tt-timeline",
            )
            st.markdown(calendar_html(patient, t, esc, localized_country), unsafe_allow_html=True)
            key_rows = [r for r in rows if r.tier in (1, 2)]
            if key_rows:
                with st.container(key="timeline_card"):
                    st.markdown(timeline_html(key_rows, t, esc), unsafe_allow_html=True)
            if rows:
                if len(key_rows) < len(rows):
                    st.caption(t("timeline.showing_key", shown=len(key_rows), total=len(rows)))
                if st.button(
                    t("timeline.show_all", n=len(rows)),
                    icon=":material/open_in_full:",
                    key="timeline_all",
                    width="stretch",
                ):
                    timeline_dialog(rows)

        # ---- 6. ask the patient (nurse prompts) ----------------------------------------------------
        section("message-question", t("assess.followups"), "amber", "6", t("assess.followups_hint"))
        items = "".join(
            f"<li><span class='tt-pill {f.priority}'>{esc(t('priority.' + f.priority))}</span>"
            f"<span>{esc(t.followup(f))}</span></li>"
            for f in fus
        )
        st.markdown(f"<div class='tt-ask'><ul>{items}</ul></div>", unsafe_allow_html=True)
        if showing_card and any(stop.kind == StopKind.TRANSIT for stop in patient.route):
            with st.expander(t("transit.inline_review")):
                inline_transit_form(edited, review=True)
        missing = [s.place for s in patient.route if s.place and not s.place_found]
        if missing:
            st.caption(t("route.not_found", places=", ".join(missing)))
        read_as = []
        for stop in patient.route:
            if stop.place_found and stop.place_matched and key(stop.place_matched) not in key(stop.place):
                match = gaz.find(stop.country_code, stop.place)
                localized = gaz.display_name(match, lang) if match else stop.place_matched
                canonical = f" ({stop.place_matched})" if localized != stop.place_matched else ""
                read_as.append(f"{stop.place} → {localized}{canonical}")
        if read_as:
            st.caption(t("route.read_as", places="; ".join(read_as)))

    # The tiers and the set-aside list use the full page width, below both panes: the
    # case summary and GP record on the left end long before the Travel Triage Card does.
    with st.container(key="tiers_full"):
        # ---- 7. tiers: every card open. Each keeps its category ("potential exposure identified",
        # "possible epidemiological match"...) as a label; record and medication checks show the
        # record field, the time since travel and the rule. -------------------------------------------
        section("virus", t("assess.tiers_title"), "navy", "7", t("assess.tiers_hint"), anchor="tt-tiers")
        for n in (1, 2, 3):
            host_items, items = tiers[n]
            if not (host_items or items):
                continue
            with st.container(key=f"tier_{n}"):
                st.markdown(tier_head(n) + host_alerts_html(host_items, t), unsafe_allow_html=True)
                # Cards side by side across the page width (2 per row; 3 for compact Tier 3), so
                # no side of the page stays empty. Every card stays open.
                per_row = 3 if n == 3 else 2
                for start in range(0, len(items), per_row):
                    cols = st.columns(per_row, gap="medium")
                    for col, d in zip(cols, items[start : start + per_row], strict=False):
                        with col:
                            render_disease(d, t, compact=(n == 3))
        if not (high or low or assessment.host_alerts):
            st.markdown(
                f"<div class='tt-group'>{esc(t('assess.none_flagged'))}</div>", unsafe_allow_html=True
            )

        # ---- diseases the rules set aside, with the reason: a compact list, always visible -------------
        if nf:
            section(
                "search",
                f"{t('assess.not_flagged')} ({len(nf)})",
                "slate",
                "",
                t("assess.not_flagged_help"),
                anchor="tt-not-flagged",
            )
            st.markdown(not_flagged_html(nf, t), unsafe_allow_html=True)

    # ---- 7. map --------------------------------------------------------------------------------------
    section("map-2", t("map.header"), "teal", "8", t("map.hint"), anchor="tt-map")
    from streamlit_folium import st_folium  # noqa: E402

    # Show the malaria risk map at once when malaria is among the results.
    flagged_ids = {d.disease.id for d in high + low}
    default_layer = "pf" if "malaria_pf" in flagged_ids else "pv" if "malaria_pv" in flagged_ids else None
    with st.container(border=True, key="card_map"):
        risk_layer = risk_layer_picker("map_layer", default=default_layer)
        show_all = st.toggle(t("map.show_all"), value=False)
        risk_legend(risk_layer)
    fmap = build_map(
        patient,
        assessment,
        alerts,
        ref,
        t,
        country_name=localized_country,
        show_all=show_all,
        risk_layer=risk_layer,
    )
    st_folium(fmap, height=580, use_container_width=True, returned_objects=[], key="map")
    map_note(patient_route=True)

    # ---- 8. clinical note: text to paste into the record, or a PDF (built in memory) -------------------
    section("clipboard-check", t("note.header"), "navy", "9", t("note.hint"), anchor="tt-note")
    ok = [s for s in statuses if s.last_success]
    checked = (
        t("note.data_checked", when=max(s.last_success for s in ok).strftime("%Y-%m-%d %H:%M")) if ok else ""
    )
    note = build_note(patient, assessment, fus, t, ref, country_name=localized_country, data_checked=checked)
    note_text = to_text(note)
    c1, c2 = st.columns([3, 1], gap="medium")
    with c1:
        st.code(note_text, language=None, wrap_lines=True, height=420)
    with c2:
        st.caption(t("note.copy_hint"))
        try:
            st.download_button(
                t("note.pdf"),
                to_pdf(note),
                file_name="travel_triage_note.pdf",
                mime="application/pdf",
                icon=":material/picture_as_pdf:",
                type="primary",
                width="stretch",
            )
        except ImportError:
            st.caption(t("note.pdf_missing"))
        except FileNotFoundError:
            st.caption(t("note.pdf_fonts_missing"))
        st.download_button(
            t("note.txt"),
            note_text,
            file_name="travel_triage_note.txt",
            mime="text/plain",
            icon=":material/download:",
            width="stretch",
        )
        st.caption(t("assess.download_note"))

with st.expander(t("map.sources"), icon=":material/satellite_alt:"):
    st.caption(t("sidebar.schedule"))
    st.markdown(source_table(statuses, t), unsafe_allow_html=True)
with st.expander(t("tab.method"), icon=":material/menu_book:"):
    lead, validity = ref.alert_window_days("who_don")
    st.markdown(
        t(
            "method.body",
            lead=lead,
            validity=validity,
            cdc=ref.alert_window_days("cdc_notices")[1],
            margin=margin,
        )
    )
    st.markdown(t("method.incubation", margin=margin))
footer()

if st.session_state.scroll_to:
    scroll_to(st.session_state.scroll_to)
    st.session_state.scroll_to = None
