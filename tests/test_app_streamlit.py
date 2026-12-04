"""Smoke test: the Streamlit app runs, checks required fields, and shows results after "Assess risk"."""

from __future__ import annotations

from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def _app():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception  # the overview (home page) renders
    return at.radio(key="view").set_value("assess").run()


def _load_demo(at, case_id):
    group = "brief" if case_id.startswith("brief_") else "showcase" if case_id == "ebola_hcw" else "more"
    if group == "more":
        at.session_state["show_all_demos"] = True  # extra cases: Advanced settings only
        at.run()  # the group list changes first, then a group can be chosen
    at.session_state["demo_group"] = group
    at.run()
    at.sidebar.selectbox(key="demo_choice").set_value(case_id).run()
    next(b for b in at.sidebar.button if b.label == "Load demo" or b.label == "Cargar demo").click().run()
    assert not at.exception


def _cards(at, level="high"):
    return [m.value for m in at.markdown if f"tt-card {level}" in m.value]


def test_nothing_is_assessed_before_submit():
    at = _app()
    assert not at.exception
    _load_demo(at, "ebola_hcw")
    assert not _cards(at)  # filled in, but not yet assessed


def test_step_bar_follows_the_answers():
    """Before "Assess risk" the step bar shows what is still unanswered, without red errors."""
    at = _app()
    bar = next(m.value for m in at.markdown if m.value.startswith("<nav class='tt-stepper"))
    assert "tt-stepi todo" in bar and "tt-stepi done" not in bar and "tt-stepi error" not in bar
    _load_demo(at, "ebola_hcw")
    bar = next(m.value for m in at.markdown if m.value.startswith("<nav class='tt-stepper"))
    assert bar.count("tt-stepi done") == 3 and "Ready to assess" in bar


def test_empty_form_lists_required_fields():
    at = _app()
    at.button(key="assess").click().run()
    assert not at.exception
    errors = [m.value for m in at.markdown if "class='tt-errors'" in m.value]
    assert errors and "Age" in errors[0] and "Symptoms" in errors[0]
    assert not _cards(at)


def test_complete_demo_shows_results_after_submit():
    at = _app()
    _load_demo(at, "ebola_hcw")
    at.button(key="assess").click().run()
    assert not at.exception
    cards = _cards(at)
    assert any("Ebola" in c for c in cards)
    assert any("Malaria (<em>P. falciparum</em>)" in c for c in cards)


def test_incomplete_demo_asks_about_the_transit():
    at = _app()
    _load_demo(at, "nigeria_egypt")  # Cairo transit: left the airport? not recorded
    at.button(key="assess").click().run()
    errors = [m.value for m in at.markdown if "class='tt-errors'" in m.value]
    assert errors and "left the airport" in errors[0]
    assert not _cards(at)


def test_app_in_spanish():
    at = _app()
    at.selectbox(key="lang").set_value("es").run()
    _load_demo(at, "dengue_delayed")
    at.button(key="assess").click().run()
    assert not at.exception
    assert any("Dengue" in c for c in _cards(at, "high"))
    assert any("Exposición potencial identificada" in c for c in _cards(at, "high"))  # category label
    # Dengue with "avoid NSAIDs" is a same-day medication-safety action: Tier 1.
    assert any("Tier 1 · Acción inmediata" in m.value for m in at.markdown if "tt-group" in m.value)


def test_guided_demo_walks_through_the_story():
    at = _app()
    at.sidebar.button(key="tour_start").click().run()
    assert not at.exception
    assert not [m.value for m in at.markdown if "class='tt-errors'" in m.value]  # starts calmly
    assert not _cards(at)  # steps 1-4: the form, top to bottom
    for _ in range(4):
        at.button(key="tour_next").click().run()
    assert not at.exception
    assert any("Malaria (<em>P. falciparum</em>)" in c for c in _cards(at))  # step 5: results
    for _ in range(2):  # map, then the clinical note
        at.button(key="tour_next").click().run()
    assert not at.exception
    assert any("Malaria (P. falciparum)" in c.value for c in at.code)


def test_worldwide_map_view():
    at = _app()
    at.radio(key="view").set_value("world").run()
    assert not at.exception
    assert any("tt-tiles five" in m.value for m in at.markdown)


def test_assess_does_not_rebuild_the_travel_table():
    """Regression: pressing "Assess risk" used to rebuild the travel table from what the
    server had received, so a cell edit the browser had not sent yet (a "No" for a
    transit, a date) disappeared and the required-field check kept failing."""
    at = _app()
    _load_demo(at, "nigeria_egypt")
    version = at.session_state.route_version
    at.button(key="assess").click().run()
    assert not at.exception
    assert at.session_state.route_version == version  # same table widget, edits kept
    at.button(key="assess").click().run()
    assert at.session_state.route_version == version


def test_travel_table_survives_a_switch_of_view():
    at = _app()
    _load_demo(at, "nigeria_egypt")
    at.radio(key="view").set_value("world").run()
    at.radio(key="view").set_value("assess").run()
    assert not at.exception
    places = list(at.session_state.route_df["place"])
    assert "Cairo" in places


def test_worldwide_table_is_compact():
    at = _app()
    at.radio(key="view").set_value("world").run()
    tables = [d.value for d in at.dataframe]
    if not tables:
        pytest.skip("no reports in the database for the default filters")
    df = tables[-1]
    assert all(len(str(p)) < 60 for p in df.iloc[:, 2])  # one place, then "+N"


# ---- stale-data banner -------------------------------------------------------------------


def _app_with_runs(tmp_path, monkeypatch, hours_ago):
    """The app on a fresh database whose sources last succeeded ``hours_ago`` hours ago."""
    pytest.importorskip("streamlit_folium")
    from datetime import UTC, datetime, timedelta

    import streamlit as st
    from sqlalchemy import update
    from streamlit.testing.v1 import AppTest

    from outbreak_collector.storage import AlertRepository
    from outbreak_collector.storage.repository import source_runs

    url = f"sqlite:///{tmp_path / 'alerts.db'}"
    repo = AlertRepository(url)
    repo.init_schema()
    at = datetime.now(UTC) - timedelta(hours=hours_ago)
    for source in ("who_don", "cdc_notices", "ecdc", "fcdo"):
        repo.record_run(source, ok=True)
    with repo.engine.begin() as conn:
        conn.execute(update(source_runs).values(last_attempt_at=at, last_success_at=at))
    monkeypatch.setenv("TT_DATABASE_URL", url)
    st.cache_data.clear()  # the app caches the database read
    try:
        return AppTest.from_file(str(APP), default_timeout=120).run()
    finally:
        st.cache_data.clear()


def _stale_banner(at):
    return [m.value for m in at.markdown if "class='tt-stale'" in m.value]


def test_stale_data_shows_a_warning(tmp_path, monkeypatch):
    at = _app_with_runs(tmp_path, monkeypatch, hours_ago=72)
    banner = _stale_banner(at)
    assert banner and "Outbreak data may be out of date" in banner[0] and "3 days" in banner[0]


def test_fresh_data_shows_no_warning(tmp_path, monkeypatch):
    at = _app_with_runs(tmp_path, monkeypatch, hours_ago=5)
    assert not at.exception
    assert _stale_banner(at) == []


@pytest.mark.parametrize("db", ["empty.db", "missing/alerts.db"])
def test_missing_or_empty_database_does_not_break_the_page(tmp_path, monkeypatch, db):
    pytest.importorskip("streamlit_folium")
    import sqlite3

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    if db == "empty.db":
        sqlite3.connect(tmp_path / db).close()  # a file with no tables
    monkeypatch.setenv("TT_DATABASE_URL", f"sqlite:///{tmp_path / db}")
    st.cache_data.clear()
    try:
        at = AppTest.from_file(str(APP), default_timeout=120).run()
        assert not at.exception
        assert "Outbreak data could not be loaded" in _stale_banner(at)[0]
        _load_demo(at, "dengue_delayed")
        at.button(key="assess").click().run()
        assert not at.exception and _cards(at)  # endemic areas still assessed
        at.radio(key="view").set_value("world").run()
        assert not at.exception
    finally:
        st.cache_data.clear()


def test_results_use_categories_not_probabilities():
    at = _app()
    at.sidebar.button(key="tour_start").click().run()
    for _ in range(4):
        at.sidebar.button(key="tour_next").click().run()  # step 5: results
    assert not at.exception
    cards = _cards(at)
    malaria = next(c for c in cards if "falciparum" in c)
    assert "tt-card high" in malaria
    # Grouped by the brief's tiers; the category stays on the card as a label.
    assert any("Tier 1 · Immediate action" in m.value for m in at.markdown if "tt-group" in m.value)
    assert "Potential exposure identified" in malaria
    assert "tt-badge" not in malaria
    assert "Must not miss · act today" in malaria  # separate warning, not a probability
    assert "Dates and incubation" in malaria and "Symptoms" in malaria  # evidence in blocks
    assert not any(">HIGH<" in c or ">LOW<" in c for c in cards)


def test_risk_maps_are_shown_without_a_click():
    """The town-level malaria map is visible by default where it matters."""
    from travel_triage.grids import GRID_FILE

    if not GRID_FILE.exists():
        pytest.skip("risk layers not built")
    at = _app()
    at.sidebar.button(key="tour_start").click().run()
    for _ in range(5):
        at.sidebar.button(key="tour_next").click().run()  # step 6: the map
    assert not at.exception
    assert at.session_state["map_layer"] == "pf"  # malaria flagged: its map is on
    at.radio(key="view").set_value("world").run()
    assert not at.exception and at.session_state["world_layer"] == "pf"


def test_source_panel_shows_age_and_a_coloured_state(tmp_path, monkeypatch):
    at = _app_with_runs(tmp_path, monkeypatch, hours_ago=14)
    table = next(m.value for m in at.markdown if "class='tt-sources'" in m.value)
    assert "14 h" in table and "tt-fresh late" in table and "Late: over 12 h" in table
    side = [m.value for m in at.sidebar.markdown if "tt-dot" in m.value]
    assert side and "tt-dot late" in side[0]


def test_overview_is_the_home_page():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception
    assert at.session_state["view"] == "overview"
    assert any("class='tt-kpis'" in m.value for m in at.markdown)
    at.button(key="ov_assess").click().run()  # "Start a patient assessment"
    assert not at.exception and at.session_state["view"] == "assess"
    assert at.button(key="assess")


def test_reviewed_signal_appears_only_in_the_overview_register(monkeypatch):
    from datetime import date

    from travel_triage.signals import OutbreakSignal, SignalReview

    review = SignalReview(
        "corroborated",
        "team-reviewer",
        date(2026, 11, 30),
        "Separate public bulletin",
        "https://example.com/bulletin",
    )
    signal = OutbreakSignal(
        "Example signal title",
        "Example outlet",
        "https://example.org/report",
        date(2026, 11, 29),
        "GB",
        "Example district",
        review,
    )
    monkeypatch.setattr("travel_triage.signals.load_signals", lambda: [signal])
    at = _app()
    assert not any(e.label == "Signals to verify" for e in at.expander)

    at.radio(key="view").set_value("overview").run()
    assert not at.exception
    register = next(e for e in at.expander if e.label == "Signals to verify")
    assert any(signal.title in item.value for item in register.markdown)
    assert any("Corroborated by a reviewer" == item.value for item in register.caption)
    assert any("team-reviewer" in item.value for item in register.text)
    assert not any(signal.title in item.value for item in at.markdown if "tt-feed" in item.value)

    at.radio(key="view").set_value("world").run()
    assert not at.exception
    assert not any(e.label == "Signals to verify" for e in at.expander)


def test_two_panes_show_the_card_and_the_timeline():
    at = _app()
    _load_demo(at, "brief_4_strongyloides")
    at.button(key="assess").click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "tt-tl-row" in text and "Strongyloidiasis" in text  # timeline row
    assert text.index("tt-tl-calendar") < text.index("tt-tl-row")
    assert "Date symptoms started" in text and "<time datetime=" in text
    assert "Typical incubation: years" in text and "class='tt-tl-ref'" in text
    assert "tt-gp" in text  # GP record on the page with the card
    assert not at.expander or all("Tier" not in e.label for e in at.expander)  # nothing folded away


def test_after_assess_the_left_pane_shows_the_case_and_edit_brings_the_form_back():
    at = _app()
    _load_demo(at, "brief_4_strongyloides")
    at.button(key="assess").click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    # Every answer from the form is in the summary (history, prevention, exposures).
    assert "tt-case-facts" in text and "Prednisolone" in text and "Malaria prophylaxis" in text
    assert ".st-key-intake_wrap { display: none; }" in text  # the form is kept, out of view
    at.button(key="edit_case").click().run()
    assert not at.exception
    assert not any(".st-key-intake_wrap { display: none; }" in m.value for m in at.markdown)
    assert at.session_state["age"] == 61  # answers kept


def test_main_demo_is_selected_when_the_app_opens():
    at = _app()
    assert at.session_state["demo_group"] == "showcase"
    assert at.sidebar.selectbox(key="demo_choice").value == "ebola_hcw"


def test_extra_cases_are_hidden_unless_asked_for():
    at = _app()
    groups = at.sidebar.get("segmented_control")[0].options
    assert len(groups) == 2 and not any("More cases" in g for g in groups)
    at.sidebar.checkbox(key="show_all_demos").check().run()
    assert any("More cases" in g for g in at.sidebar.get("segmented_control")[0].options)


def test_demo_placeholder_from_old_session_recovers_on_language_change():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=120)
    at.session_state["demo_choice"] = "— enter a new patient —"
    at.session_state["demo_group"] = "brief"  # groups other than the main demo start empty
    at.session_state["lang"] = "de"
    at.run()
    assert not at.exception
    assert at.sidebar.selectbox(key="demo_choice").value is None
    at.selectbox(key="lang").set_value("en").run()
    assert not at.exception
    assert at.sidebar.selectbox(key="demo_choice").value is None


def test_worldwide_country_filter_scopes_table_and_report_counts(monkeypatch):
    from datetime import date, timedelta

    from app_helpers import alert

    report = alert("dengue", "BR", alert_id=1)
    report.published = date.today()
    report.places.extend(
        alert("dengue", "AT", precision="admin1", admin1="Vienna", lat=48.2, lon=16.4).places
    )
    report.source_updated = date.today()
    report.title = "Wöchentlicher Lagebericht"
    other = alert("cholera", "HT", source="ecdc", alert_id=2)
    other.published = date.today() - timedelta(days=1)
    monkeypatch.setattr("travel_triage.alerts.load_alerts", lambda _url: ([report, other], []))

    pytest.importorskip("streamlit_folium")
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_data.clear()
    try:
        at = AppTest.from_file(str(APP), default_timeout=120).run()
        assert any("WHO" in m.value and "ECDC" in m.value and "tt-split-row" in m.value for m in at.markdown)
        at.radio(key="view").set_value("world").run()
        assert len(at.dataframe[-1].value) == 2
        at.text_input(key="world_disease_query").set_value("wochENTlicher lagebericht").run()
        assert len(at.dataframe[-1].value) == 1
        at.text_input(key="world_disease_query").set_value("").run()

        at.multiselect(key="world_countries").select("AT").run()
        assert not at.exception
        assert at.dataframe[-1].value["Place"].tolist() == ["Vienna, Austria"]
        tiles = next(m.value for m in at.markdown if "tt-tiles five" in m.value)
        assert "<div class='n'>1</div><div class='l'>Countries</div>" in tiles
        assert any("Report colours show publisher type" in m.value for m in at.markdown)
        assert any("estimated parasite prevalence" in m.value for m in at.markdown)
        assert at.dataframe[-1].value["Updated by publisher"].tolist() == [date.today()]
        assert any(
            button.proto.label == "Download filtered reports (CSV)" for button in at.get("download_button")
        )

        at.selectbox(key="lang").set_value("de").run()
        assert not at.exception
        assert at.multiselect(key="world_countries").value == ["AT"]
        assert at.dataframe[-1].value.iloc[:, 2].tolist() == ["Vienna, Österreich"]
        at.multiselect(key="world_regions").select(("AT", "Vienna")).run()
        at.multiselect(key="world_publishers").select("who_don").run()
        at.select_slider(key="world_days").set_value("custom").run()
        at.date_input(key="world_date_range").set_value((date.today(), date.today())).run()
        assert not at.exception
        assert at.dataframe[-1].value.iloc[:, 2].tolist() == ["Vienna, Österreich"]
    finally:
        st.cache_data.clear()


def test_inline_transit_answer_reassesses_and_persists_in_the_intake():
    at = _app()
    _load_demo(at, "nigeria_egypt")
    at.button(key="assess").click().run()
    assert not at.exception
    assert at.session_state.submitted is None

    assert any("Required information still missing (1)" in item.value for item in at.markdown)
    question = next(r for r in at.radio if r.label == "Did the patient leave the airport in Cairo?")
    assert question.options == ["Yes", "No", "Unknown"]
    assert question.value == "unknown"
    at.button(key="apply_inline_transits").click().run()
    assert not at.exception
    assert at.session_state.submitted is None

    question = next(r for r in at.radio if "Cairo" in r.label and "leave the airport" in r.label)
    question.set_value("no")
    at.button(key="apply_inline_transits").click().run()
    assert not at.exception
    assert at.session_state.submitted.route[1].left_airport is False
    assert at.session_state.route_df.loc[1, "left_airport"] == "no"
    assert _cards(at)
    assert any("Assessment updated" in item.value for item in at.success)

    question = next(r for r in at.radio if "Cairo" in r.label and "leave the airport" in r.label)
    assert question.value == "no"
    question.set_value("yes")
    at.button(key="apply_inline_transits").click().run()
    assert not at.exception
    assert at.session_state.submitted.route[1].left_airport is True
    assert at.session_state.route_df.loc[1, "left_airport"] == "yes"
    assert at.session_state.transit_feedback["changes"] is not None


def test_inline_transit_review_explains_a_changed_disease_category(monkeypatch):
    from datetime import date, timedelta

    pytest.importorskip("streamlit_folium")
    import streamlit as st
    from app_helpers import alert

    cairo_report = alert("dengue", "EG", precision="city", city="Cairo", lat=30.04, lon=31.24)
    cairo_report.published = date.today() - timedelta(days=12)
    monkeypatch.setattr("travel_triage.alerts.load_alerts", lambda _url: ([cairo_report], []))
    st.cache_data.clear()
    try:
        at = _app()
        _load_demo(at, "nigeria_egypt")
        at.multiselect(key="symptoms").select("rash")
        at.button(key="assess").click().run()
        question = next(r for r in at.radio if "Cairo" in r.label and "leave the airport" in r.label)
        question.set_value("yes")
        at.button(key="apply_inline_transits").click().run()
        assert not at.exception
        assert any("Dengue" in card for card in _cards(at))

        question = next(r for r in at.radio if "Cairo" in r.label and "leave the airport" in r.label)
        question.set_value("no")
        at.button(key="apply_inline_transits").click().run()
        assert not at.exception
        assert any(
            "Dengue: Potential exposure identified" in m.value
            and "→ Possible epidemiological match" in m.value
            for m in at.markdown
        )
        assert any("Cairo was an airport transit only" in item.value for item in at.caption)
    finally:
        st.cache_data.clear()


def test_free_text_findings_are_offered_and_added_with_one_click():
    """Words in the free-text boxes are offered after "Assess risk"; nothing changes until the
    clinician adds them, and added items are marked "free text" in the case and the audit trail."""
    at = _app()
    _load_demo(at, "dengue_delayed")  # history: "advised ibuprofen", "gum bleeding"
    at.button(key="assess").click().run()
    assert not at.exception
    labels = [c.label for c in at.checkbox if c.key and c.key.startswith("ft_pick_")]
    assert any("“ibuprofen”" in label for label in labels)
    assert any("“gum bleeding”" in label for label in labels)
    text = " ".join(m.value for m in at.markdown)
    assert "Found in the free text" in text
    assert "added by the clinician from the free text" not in text  # not used before it is added
    assert "bleeding" not in at.session_state["symptoms"]
    next(b for b in at.button if b.label == "Add selected and reassess").click().run()
    assert not at.exception
    assert "bleeding" in at.session_state["symptoms"]
    text = " ".join(m.value for m in at.markdown)
    assert "ibuprofen&quot;: added by the clinician" in text or 'ibuprofen": added by the clinician' in text
    assert "From the free text" in text  # one line in the case summary, no tag on each item
    assert not [c for c in at.checkbox if c.key and c.key.startswith("ft_pick_")]  # nothing left to add


def test_free_text_can_be_kept_as_text_only():
    at = _app()
    _load_demo(at, "dengue_delayed")
    at.button(key="assess").click().run()
    next(b for b in at.button if b.label == "Keep as text only").click().run()
    assert not at.exception
    assert not [c for c in at.checkbox if c.key and c.key.startswith("ft_pick_")]
    text = " ".join(m.value for m in at.markdown)
    assert "Kept as text only" in text and "bleeding" not in at.session_state["symptoms"]


def test_same_day_box_answers_isolation_once():
    """Isolation is one answer for the patient (its own row), never conflicting chips per item."""
    at = _app()
    _load_demo(at, "sierra_leone_malaria_lassa")
    at.button(key="assess").click().run()
    assert not at.exception
    box = next(m.value for m in at.markdown if m.value.startswith("<div class='tt-redflags'>"))
    assert box.count("tt-iso-row") == 2  # isolation, then the act-today list
    assert "Isolate now" in box and "tt-noiso" not in box
    # Matched risks use the full page width, below both panes.
    assert any("tt-card" in m.value for m in at.markdown)


def test_card_shows_tier_1_and_2_timelines_and_a_window_with_all_of_them():
    at = _app()
    _load_demo(at, "ebola_hcw")
    at.button(key="assess").click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "tt-tl-group tier1" in text and "tt-tl-group tier3" not in text
    shown = text.count("class='tt-tl-row'")
    assert shown > 0
    caption = " ".join(c.value for c in at.caption)
    assert "Showing Tier 1 and Tier 2" in caption
    button = at.button(key="timeline_all")
    assert button.label.startswith("See all timelines (")
    total = int(button.label.split("(")[1].rstrip(")"))
    assert total > shown

    button.click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "tt-tl-group tier3" in text  # the window lists every row, Tier 3 included
    assert text.count("class='tt-tl-row'") == shown + total
