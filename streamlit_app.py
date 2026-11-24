"""Travel Triage: the clinician web app (Streamlit).

Run locally:   streamlit run streamlit_app.py

One page, top to bottom, in the order of a consultation: patient, travel,
prevention and exposures, the questions still to ask, then the results and
the map. This file only draws the interface. The logic lives in src/travel_triage/
(risk engine, follow-up prompts, map) and is tested without Streamlit.

Privacy: everything typed here lives in the Streamlit session (server
memory) for as long as the browser tab is open. Nothing is written to disk,
logged, or sent to another service.
"""

from __future__ import annotations

import html
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))

from outbreak_collector.config import load_settings  # noqa: E402
from travel_triage.alerts import load_alerts  # noqa: E402
from travel_triage.demo import load_demo_cases, to_patient  # noqa: E402
from travel_triage.followup import follow_ups  # noqa: E402
from travel_triage.i18n import Translator, available_languages  # noqa: E402
from travel_triage.mapview import build_map  # noqa: E402
from travel_triage.patient import Patient, Stop, StopKind  # noqa: E402
from travel_triage.places import default_gazetteer  # noqa: E402
from travel_triage.reference import default_reference  # noqa: E402
from travel_triage.rules import (  # noqa: E402
    AUTHORITY_RANK, Assessment, DiseaseAssessment, Level, alert_window, assess,
)

st.set_page_config(page_title="Travel Triage", page_icon="🧭", layout="wide")

KIND_ICON = {"for": "▲", "against": "▼", "info": "•"}
CSS = (Path(__file__).parent / "assets" / "style.css").read_text(encoding="utf-8")
# --------------------------------------------------------------------------
# cached data (shared by all sessions; contains no patient data)
# --------------------------------------------------------------------------

@st.cache_resource
def reference():
    return default_reference()


@st.cache_resource
def gazetteer():
    return default_gazetteer()


@st.cache_data(ttl=900, show_spinner=False)
def alerts_and_status():
    return load_alerts(load_settings().database_url)


ref, gaz = reference(), gazetteer()
alerts, statuses = alerts_and_status()
COUNTRIES = gaz.country_options()                       # [(code, name)]
NAME_TO_CODE = {name: code for code, name in COUNTRIES}
CODE_TO_NAME = {code: name for code, name in COUNTRIES}


def make_translator(lang: str) -> Translator:
    """Translator that also turns symptom/exposure ids into (translated) labels."""
    base = Translator(lang)
    options = {"symptom": ref.symptoms, "exposure": ref.exposures}

    def lookup(kind, value):
        opt = options.get(kind, {}).get(value)
        return base.label(kind, value, opt.label if opt else value)

    return Translator(lang, label_lookup=lookup)


# --------------------------------------------------------------------------
# session state: the form
# --------------------------------------------------------------------------

ROUTE_COLUMNS = ["country", "place", "kind", "arrived", "left", "left_airport"]


def empty_route() -> pd.DataFrame:
    df = pd.DataFrame({c: pd.Series(dtype="object") for c in ROUTE_COLUMNS})
    df["arrived"] = pd.Series(dtype="object")
    df["left"] = pd.Series(dtype="object")
    return df


DEFAULTS = dict(age=None, sex="unknown", pregnant=None, history="", symptoms=[], other_symptoms="",
                onset=None, transits_asked=False, vaccines=[], vaccines_asked=False,
                prophylaxis="unknown", exposures=[], exposures_asked=False)


def init_state() -> None:
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v)
    st.session_state.setdefault("route_df", empty_route())
    st.session_state.setdefault("route_version", 0)
    st.session_state.setdefault("seen_on", date.today())


def load_patient_into_form(p: Patient) -> None:
    st.session_state.update(
        age=p.age, sex=p.sex, pregnant=p.pregnant, history=p.medical_history, symptoms=p.symptoms,
        other_symptoms=p.other_symptoms, onset=p.onset, transits_asked=p.transits_asked,
        vaccines=p.vaccines, vaccines_asked=p.vaccines_asked, prophylaxis=p.malaria_prophylaxis,
        exposures=p.exposures, exposures_asked=p.exposures_asked, seen_on=p.seen_on,
    )
    rows = [{
        "country": CODE_TO_NAME.get(s.country_code, s.country_code), "place": s.place,
        "kind": s.kind.value, "arrived": s.arrived, "left": s.left,
        "left_airport": {True: "yes", False: "no", None: ""}[s.left_airport],
    } for s in p.route]
    st.session_state.route_df = pd.DataFrame(rows, columns=ROUTE_COLUMNS) if rows else empty_route()
    st.session_state.route_version += 1   # forces the table widget to reload


def on_load_demo(cases: dict) -> None:
    choice = st.session_state.get("demo_choice")
    if choice in cases:
        load_patient_into_form(to_patient(cases[choice]))


def on_clear() -> None:
    load_patient_into_form(Patient())
    st.session_state.demo_choice = None


def _as_date(v) -> date | None:
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def route_from_table(df: pd.DataFrame) -> list[Stop]:
    stops = []
    for _, r in df.iterrows():
        code = NAME_TO_CODE.get(r.get("country") or "")
        if not code:
            continue
        place = r.get("place")
        place = "" if place is None or (isinstance(place, float) and pd.isna(place)) else str(place).strip()
        kind = StopKind.TRANSIT if r.get("kind") == "transit" else StopKind.STAY
        left_airport = {"yes": True, "no": False}.get(r.get("left_airport") or "")
        stops.append(gaz.locate(Stop(code, place, kind, _as_date(r.get("arrived")), _as_date(r.get("left")),
                                     left_airport if kind == StopKind.TRANSIT else None)))
    return stops


# --------------------------------------------------------------------------
# rendering helpers
# --------------------------------------------------------------------------

def esc(text) -> str:
    return html.escape(str(text))


def section(icon: str, title: str, colour: str, num: str = "", hint: str = "") -> None:
    """A bold coloured band that opens each part of the page."""
    st.markdown(
        f"<div class='tt-section {colour}'><span class='tt-ico'>{icon}</span><h2>{esc(title)}</h2>"
        f"<span class='tt-num'>{esc(num)}</span></div>"
        + (f"<div class='tt-hint'>{esc(hint)}</div>" if hint else ""), unsafe_allow_html=True)


def md_inline(text: str) -> str:
    """Escape, then turn **bold** into <b> (the only markup our sentences use)."""
    out = esc(text)
    parts = out.split("**")
    return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))


def human_age(hours: float | None, t) -> str:
    if hours is None:
        return t("sidebar.never")
    if hours < 1:
        return t("sidebar.updated", age=f"{int(hours * 60)} min")
    if hours < 48:
        return t("sidebar.updated", age=f"{hours:.0f} h")
    return t("sidebar.updated", age=f"{hours / 24:.0f} d")


def evidence_rows(d: DiseaseAssessment, t, advice: bool) -> pd.DataFrame | None:
    rows, seen = [], set()
    items = [e for e in d.evidence if e.context_only == advice]
    for e in sorted(items, key=lambda e: (AUTHORITY_RANK.get(e.alert.source_authority, 9),
                                          -(e.alert.published or date.min).toordinal())):
        a = e.alert
        if a.alert_id in seen:
            continue
        seen.add(a.alert_id)
        _, until = alert_window(a, ref) if a.published else (None, None)
        rows.append({
            t("evidence.source"): a.source_label,
            t("evidence.authority"): t(f"authority.{a.source_authority}"),
            t("evidence.level"): a.severity or "—",
            t("evidence.status"): t(f"status.{a.status}"),
            t("evidence.published"): a.published,
            t("evidence.until"): until,
            t("evidence.place"): e.place.label,
            t("evidence.basis"): t(f"basis.{e.place.basis}"),
            t("evidence.distance"): f"{e.distance_km} km" if e.distance_km is not None else "—",
            t("evidence.link"): a.url,
        })
    return pd.DataFrame(rows) if rows else None


def card_summary(d: DiseaseAssessment, t) -> list[str]:
    """The 3 most telling reasons, for the card face."""
    best = next((f for f in d.findings if f.level == d.level), d.findings[0])
    picks = [r for r in best.reasons if r.kind == "for"][:2] + [r for r in best.reasons + d.modifiers
                                                                 if r.kind == "against"][:1]
    if d.level == Level.NOT_FLAGGED:
        picks = [r for r in best.reasons if r.kind == "against"][:2]
    return [t.reason(r) for r in picks]


def render_disease(d: DiseaseAssessment, t) -> None:
    dis = d.disease
    lvl = d.level.value
    tags = []
    if any(f.link == "outbreak" for f in d.findings):
        tags.append(t("tag.outbreak"))
    if any(f.link == "endemic" for f in d.findings):
        tags.append(t("tag.endemic"))
    if d.must_not_miss:
        tags.append(t("tag.must_not_miss"))
    why = "".join(f"<li>{esc(x)}</li>" for x in card_summary(d, t))
    flag = (f"<div class='tt-flag'>⚠️ {esc(dis.red_flag)}</div>"
            if dis.red_flag and d.level != Level.NOT_FLAGGED else "")
    tests = (f"<div class='tt-tests'>🧪 <b>{esc(t('assess.tests'))}:</b> {esc(dis.suggested_tests)}</div>"
             if d.level != Level.NOT_FLAGGED and dis.suggested_tests else "")
    st.markdown(
        f"<div class='tt-card {lvl}'><div class='tt-card-head'>"
        f"<span class='tt-badge'>{esc(t('level.' + lvl))}</span><span class='tt-name'>{esc(dis.name)}</span>"
        + "".join(f"<span class='tt-tag'>{esc(x)}</span>" for x in tags)
        + f"</div><div class='tt-card-body'><ul class='tt-why'>{why}</ul>{flag}{tests}</div></div>",
        unsafe_allow_html=True)

    with st.expander(t("assess.details")):
        shown = [f for f in d.findings if f.level == d.level] or d.findings
        lines = []
        for f in shown:
            lines += ["", f"**📍 {t('assess.at_stop', stop=f.stop_label)}**", ""]
            lines += [f"- {KIND_ICON[r.kind]} {t.reason(r)}" for r in f.reasons]
        if d.modifiers:
            lines.append("")
            lines += [f"- {KIND_ICON[r.kind]} {t.reason(r)}" for r in d.modifiers]
        st.markdown("\n".join(lines))

        table = evidence_rows(d, t, advice=False)
        if table is not None:
            st.markdown(f"**📰 {t('assess.evidence')}**")
            st.dataframe(table.head(8), hide_index=True,
                         column_config={t("evidence.link"): st.column_config.LinkColumn(display_text="open ↗")})
            notes = [t("evidence.level_note")]
            scales = sorted({e.alert.level_scale for e in d.evidence if e.alert.level_scale and e.alert.severity})
            notes += scales
            if len(table) > 8:
                notes.append(t("evidence.more", n=len(table) - 8))
            st.caption(" · ".join(notes))
        advice = evidence_rows(d, t, advice=True)
        if advice is not None:
            st.markdown(f"**🧳 {t('assess.advice')}**")
            st.caption(t("assess.advice_note"))
            st.dataframe(advice[[t("evidence.source"), t("evidence.published"), t("evidence.place"),
                                 t("evidence.link")]].head(5), hide_index=True,
                         column_config={t("evidence.link"): st.column_config.LinkColumn(display_text="open ↗")})

        c1, c2 = st.columns(2)
        with c1:
            st.caption(t("assess.incubation", min=_n(dis.incubation_min_days), max=_n(dis.incubation_max_days),
                         typical=dis.incubation_typical or "—"))
            st.caption(t("assess.transmission", text=dis.transmission))
        with c2:
            qs = dis.followup_list()
            if qs:
                st.markdown(f"**❓ {t('assess.questions')}**\n\n" + "\n".join(f"- {q}" for q in qs))
            links = " · ".join(f"[{name}]({url})" for name, url in (("CDC", dis.source_cdc), ("WHO", dis.source_who)) if url)
            if links:
                st.caption(f"{t('assess.references')}: {links}")
        if dis.provisional:
            st.caption("ℹ️ " + t("assess.provisional", notes=dis.verification_notes))


def _n(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


def text_summary(p: Patient, a: Assessment, fus, t) -> str:
    lines = [t("export.title"), f"{t('export.generated')}: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", ""]
    lines.append(f"{t('export.route')}:")
    for i, s in enumerate(p.route, 1):
        kind = t("route.transit") if s.kind == StopKind.TRANSIT else t("route.stay")
        lines.append(f"  {i}. {s.place or ''} {CODE_TO_NAME.get(s.country_code, s.country_code)} ({kind}) "
                     f"{s.arrived or '?'} -> {s.left or '?'}")
    lines.append(f"{t('patient.onset')}: {p.onset or '?'}")
    for level, head in ((Level.HIGH, "assess.high"), (Level.LOW, "assess.low")):
        items = a.by_level(level)
        if items:
            lines += ["", t(head).upper()]
            for d in items:
                lines.append(f"* {d.disease.name}")
                lines += [f"    - {t.reason(r)}" for r in d.reasons]
                lines.append(f"    {t('assess.tests')}: {d.disease.suggested_tests}")
    if fus:
        lines += ["", t("export.followups").upper()] + [f"* [{t('priority.' + f.priority)}] {t.followup(f)}" for f in fus]
    lines += ["", t("export.footer")]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# page
# --------------------------------------------------------------------------

init_state()
demo_cases = {c["id"]: c for c in load_demo_cases()}
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

with st.sidebar:
    langs = available_languages()
    lang = st.selectbox("🌐 Language / Idioma", list(langs), format_func=lambda c: langs[c], key="lang")
    t = make_translator(lang)

    st.subheader(f"🧪 {t('sidebar.demo')}")
    st.selectbox(t("sidebar.demo"), [None, *demo_cases], key="demo_choice", label_visibility="collapsed",
                 format_func=lambda k: t("sidebar.demo_none") if k is None else demo_cases[k]["title"])
    if st.session_state.demo_choice:
        st.caption(demo_cases[st.session_state.demo_choice]["summary"])
    b1, b2 = st.columns(2)
    b1.button(t("sidebar.demo_load"), on_click=on_load_demo, args=(demo_cases,), type="primary",
              disabled=not st.session_state.demo_choice, width="stretch")
    b2.button(t("sidebar.clear"), on_click=on_clear, width="stretch")

    st.subheader(f"⚙️ {t('sidebar.settings')}")
    margin = st.slider(t("sidebar.margin"), 0, 21, ref.settings["timing"]["incubation_margin_days"],
                       help=t("sidebar.margin_help"), key="margin")

    st.subheader(f"🛰️ {t('sidebar.data')}")
    st.caption(t("sidebar.schedule"))
    for s in statuses:
        flag = "🟢" if s.status == "ok" else "🔴"
        extra = f" · {t('sidebar.error')}" if s.status != "ok" else ""
        st.caption(f"{flag} **{s.label}**: {human_age(s.age_hours(), t)}{extra}")
    st.caption(t("sidebar.alerts_count", n=len(alerts)))

# ---- header ---------------------------------------------------------------------------
st.markdown(
    f"<div class='tt-banner'><h1>Travel <span>Triage</span></h1>"
    f"<div class='tt-sub'>{esc(t('app.tagline'))}</div>"
    f"<div class='tt-chips'><span class='tt-chip'>🛰️ {esc(t('chip.sources'))}</span>"
    f"<span class='tt-chip'>🔒 {esc(t('chip.privacy'))}</span>"
    f"<span class='tt-chip'>🔎 {esc(t('chip.explainable'))}</span></div></div>"
    "<div class='tt-stripe'><span style='background:#1d5fa8'></span><span style='background:#0e8a8c'></span>"
    "<span style='background:#2e8b57'></span><span style='background:#e8a317'></span>"
    "<span style='background:#d64545'></span><span style='background:#6a3fa0'></span></div>"
    f"<div class='tt-disclaimer'>{md_inline(t('app.disclaimer'))}</div>",
    unsafe_allow_html=True)

# Wide screens: the form on the left, what to ask and the summary on the right.
# Narrow screens: Streamlit stacks the two columns.
left, right = st.columns([1.35, 1], gap="large")

with left:
    # ---- 1. patient ----------------------------------------------------------------------
    section("🧑‍⚕️", t("patient.header"), "blue", "1", t("app.privacy_short"))
    with st.container(border=True):
        c1, c2, c3 = st.columns([1, 1, 1.3])
        c1.number_input(t("patient.age"), min_value=0, max_value=120, step=1, key="age")
        c2.selectbox(t("patient.sex"), ["female", "male", "unknown"], key="sex",
                     format_func=lambda v: t(f"sex.{v}"))
        if st.session_state.sex == "female":
            c3.radio(t("patient.pregnant"), [None, True, False], key="pregnant", horizontal=True,
                     format_func=lambda v: t({None: "yesno.unknown", True: "yesno.yes", False: "yesno.no"}[v]))
        c1, c2 = st.columns([2, 1])
        c1.multiselect(t("patient.symptoms"), list(ref.symptoms), key="symptoms",
                       format_func=lambda s: t.label("symptom", s, ref.symptoms[s].label))
        c2.date_input(t("patient.onset"), key="onset", value=None, max_value=date.today(), format="DD/MM/YYYY")
        c1, c2 = st.columns(2)
        c1.text_area(t("patient.history"), key="history", help=t("patient.history_help"), height=90)
        c2.text_area(t("patient.other_symptoms"), key="other_symptoms", height=90)

    # ---- 2. travel ------------------------------------------------------------------------
    section("✈️", t("route.header"), "teal", "2", t("route.help"))
    with st.container(border=True):
        edited = st.data_editor(
            st.session_state.route_df, num_rows="dynamic", hide_index=True, width="stretch",
            key=f"route_editor_{st.session_state.route_version}",
            column_config={
                "country": st.column_config.SelectboxColumn(t("route.country"), options=[n for _, n in COUNTRIES],
                                                            required=True, width="medium"),
                "place": st.column_config.TextColumn(t("route.place"), width="medium"),
                "kind": st.column_config.SelectboxColumn(t("route.kind"), options=["stay", "transit"],
                                                         default="stay", format_func=lambda v: t(f"route.{v}")),
                "arrived": st.column_config.DateColumn(t("route.arrived"), format="DD/MM/YYYY"),
                "left": st.column_config.DateColumn(t("route.left"), format="DD/MM/YYYY"),
                "left_airport": st.column_config.SelectboxColumn(
                    t("route.left_airport"), options=["", "yes", "no"],
                    format_func=lambda v: {"yes": t("yesno.yes"), "no": t("yesno.no")}.get(v or "", "—")),
            },
        )
        st.checkbox(t("route.transits_asked"), key="transits_asked")

    # ---- 3. prevention and exposures ----------------------------------------------------------
    section("🛡️", t("history.header"), "green", "3")
    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            st.multiselect(f"💉 {t('history.vaccines')}", list(ref.vaccines), key="vaccines",
                           format_func=lambda v: t.label("vaccine", v, ref.vaccines[v].label))
            st.checkbox(t("history.vaccines_asked"), key="vaccines_asked")
            st.radio(f"💊 {t('history.prophylaxis')}", ["yes", "no", "unknown"], key="prophylaxis",
                     horizontal=True, format_func=lambda v: t(f"prophylaxis.{v}"))
        with c2:
            st.multiselect(f"🦟 {t('history.exposures')}", list(ref.exposures), key="exposures",
                           format_func=lambda v: t.label("exposure", v, ref.exposures[v].label))
            st.checkbox(t("history.exposures_asked"), key="exposures_asked")

# ---- run the engine (in memory only; nothing is stored or logged) ------------------------------------
route = route_from_table(edited)
patient = Patient(
    age=st.session_state.age, sex=st.session_state.sex,
    pregnant=st.session_state.pregnant if st.session_state.sex == "female" else None,
    medical_history=st.session_state.history, symptoms=list(st.session_state.symptoms),
    other_symptoms=st.session_state.other_symptoms, onset=st.session_state.onset, route=route,
    transits_asked=st.session_state.transits_asked, vaccines=list(st.session_state.vaccines),
    vaccines_asked=st.session_state.vaccines_asked, malaria_prophylaxis=st.session_state.prophylaxis,
    exposures=list(st.session_state.exposures), exposures_asked=st.session_state.exposures_asked,
    seen_on=st.session_state.seen_on,
)
assessment = assess(patient, alerts, ref, margin_days=margin, country_name=gaz.country_name)
fus = follow_ups(patient, assessment, ref, country_name=gaz.country_name)
high, low, nf = (assessment.by_level(lv) for lv in (Level.HIGH, Level.LOW, Level.NOT_FLAGGED))

with right:
    # ---- 4. ask the patient -------------------------------------------------------------------
    section("💬", t("assess.followups"), "amber", "4", t("assess.followups_hint"))
    items = "".join(
        f"<li><span class='tt-pill {f.priority}'>{esc(t('priority.' + f.priority))}</span>"
        f"<span>{esc(t.followup(f))}</span></li>" for f in fus)
    st.markdown(f"<div class='tt-ask'><ul>{items}</ul></div>", unsafe_allow_html=True)
    missing = [s.place for s in route if s.place and not s.place_found]
    if missing:
        st.caption("📍 " + t("route.not_found", places=", ".join(missing)))

    # ---- summary ----------------------------------------------------------------------------------
    section("📊", t("assess.summary_title"), "coral", "", t("assess.header_hint"))
    if not route:
        st.info(f"👈 {t('assess.empty')}")
    else:
        st.markdown(
            "<div class='tt-tiles'>"
            f"<div class='tt-tile high'><div class='n'>{len(high)}</div><div class='l'>{esc(t('tile.high'))}</div></div>"
            f"<div class='tt-tile low'><div class='n'>{len(low)}</div><div class='l'>{esc(t('tile.low'))}</div></div>"
            f"<div class='tt-tile nf'><div class='n'>{len(nf)}</div><div class='l'>{esc(t('tile.nf'))}</div></div>"
            "</div>", unsafe_allow_html=True)
        flags = [d for d in high if d.disease.red_flag]
        if flags:
            st.markdown(
                f"<div class='tt-redflags'><b>🚨 {esc(t('assess.red_flags'))}</b><ul>"
                + "".join(f"<li><b>{esc(d.disease.name)}</b>: {esc(d.disease.red_flag)}</li>" for d in flags)
                + "</ul></div>", unsafe_allow_html=True)
        if not high:
            st.success(f"✅ {t('assess.none_high')}")
        st.info(f"💡 {t('assess.unrelated')}")

# ---- 5. results: one card per disease, two per row on wide screens ----------------------------------
if route and (high or low):
    section("🩺", t("assess.header"), "coral", "5")


def card_grid(items: list[DiseaseAssessment]) -> None:
    cols = st.columns(2, gap="medium")
    for i, d in enumerate(items):
        with cols[i % 2]:
            render_disease(d, t)


if route and high:
    st.markdown(f"<div class='tt-group' style='color:#b52f2f'>🔴 {esc(t('assess.high'))}</div>",
                unsafe_allow_html=True)
    card_grid(high)
if route and low:
    st.markdown(f"<div class='tt-group' style='color:#a86600'>🟠 {esc(t('assess.low'))}</div>",
                unsafe_allow_html=True)
    card_grid(low)

# ---- 6. map ------------------------------------------------------------------------------------------
section("🗺️", t("map.header"), "purple", "6", t("map.hint"))
from streamlit_folium import st_folium  # noqa: E402

c1, c2 = st.columns(2)
show_all = c1.toggle(t("map.show_all"), value=not route)
tiles = c2.toggle(t("map.tiles"), value=True, help=t("map.tiles_help"))
fmap = build_map(patient, assessment, alerts, ref, t, country_name=gaz.country_name,
                 show_all=show_all, tiles=tiles)
st_folium(fmap, height=560, use_container_width=True, returned_objects=[], key="map")
st.caption(t("map.legend"))

# ---- more: not flagged, download, sources, method ----------------------------------------------------------
if route and nf:
    with st.expander(f"⚪ {t('assess.not_flagged')} ({len(nf)})"):
        st.caption(t("assess.not_flagged_help"))
        for d in nf:
            render_disease(d, t)
if route:
    st.download_button(f"⬇️ {t('assess.download')}", text_summary(patient, assessment, fus, t),
                       file_name="travel_triage_summary.txt", mime="text/plain", help=t("assess.download_note"))
with st.expander(f"🛰️ {t('map.sources')}"):
    st.caption(t("sidebar.schedule"))
    st.dataframe(pd.DataFrame([{
        t("map.source"): s.label,
        t("map.last_update"): s.last_success.strftime("%Y-%m-%d %H:%M") if s.last_success else "—",
        t("map.status"): s.status or "—",
    } for s in statuses]), hide_index=True)
with st.expander(f"📘 {t('tab.method')}"):
    lead, validity = ref.alert_window_days("who_don")
    st.markdown(t("method.body", lead=lead, validity=validity, cdc=ref.alert_window_days("cdc_notices")[1],
                  margin=margin))
st.markdown(f"<div class='tt-muted' style='margin-top:1.5rem'>{md_inline(t('app.privacy'))}</div>",
            unsafe_allow_html=True)
