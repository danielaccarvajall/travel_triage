"""The travel table on the intake form: Type is required, "Left airport?" follows it,
and the quick place search adds a town, region or country with one pick."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from travel_triage import route_table as rt
from travel_triage.patient import Stop, StopKind
from travel_triage.places import PlaceOption, default_gazetteer
from travel_triage.validation import form_problems


def table(*rows) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(rt.ROUTE_COLUMNS, r, strict=True)) for r in rows], columns=rt.ROUTE_COLUMNS)


def test_stays_show_not_applicable_and_transits_ask_until_answered():
    """Regression: a stay showed a grey "None" under "Left airport?"."""
    loaded = rt.table_from_stops(
        [
            Stop("CD", "Goma", StopKind.STAY, date(2026, 10, 25), date(2026, 11, 20)),
            Stop("ET", "Addis Ababa", StopKind.TRANSIT, date(2026, 11, 25), date(2026, 11, 25)),
            Stop("EG", "Cairo", StopKind.TRANSIT, date(2026, 11, 25), date(2026, 11, 25), left_airport=False),
        ]
    )
    assert loaded["left_airport"].tolist() == [rt.AIRPORT_NA, rt.AIRPORT_ASK, "no"]
    assert loaded["kind"].tolist() == ["stay", "transit", "transit"]
    assert not loaded.isna().any().any() or loaded[["kind", "left_airport", "place"]].notna().all().all()


def test_changing_the_type_updates_left_airport():
    t = table(
        ("RW", "Musanze", "transit", None, None, rt.AIRPORT_NA),  # was a stay, now a transit
        ("ET", "Addis Ababa", "stay", None, None, "no"),  # was a transit, now a stay
        ("EG", "Cairo", "transit", None, None, "yes"),  # answered: kept
        ("KE", "", None, None, None, None),  # a new row: Type still to choose
    )
    assert rt.needs_fix(t)
    fixed = rt.normalise(t)
    assert fixed["left_airport"].tolist() == [rt.AIRPORT_ASK, rt.AIRPORT_NA, "yes", rt.AIRPORT_NA]
    assert fixed["kind"].tolist() == ["transit", "stay", "transit", rt.KIND_UNSET]
    assert not rt.needs_fix(fixed)


def test_cells_are_read_back_for_the_engine():
    assert rt.parse_kind("stay") is StopKind.STAY
    assert rt.parse_kind(rt.KIND_UNSET) is None and rt.parse_kind(None) is None
    assert rt.parse_left_airport("yes") is True and rt.parse_left_airport("no") is False
    assert rt.parse_left_airport(rt.AIRPORT_ASK) is None and rt.parse_left_airport(rt.AIRPORT_NA) is None


def test_editor_changes_are_kept_when_a_row_is_added():
    base = table(("CD", "Goma", "stay", date(2026, 10, 25), date(2026, 11, 20), rt.AIRPORT_NA))
    changes = {
        "edited_rows": {0: {"left": "2026-11-21"}},
        "added_rows": [{"country": "RW", "kind": "transit"}, {}],  # the second is an untouched blank row
        "deleted_rows": [],
    }
    current = rt.apply_editor_changes(base, changes)
    assert len(current) == 2 and current.loc[0, "left"] == "2026-11-21"
    added = rt.append_place(
        rt.normalise(current), PlaceOption("Musanze", "Northern Province, Rwanda", "RW", "Musanze", "city")
    )
    assert added["place"].tolist() == ["Goma", "", "Musanze"]
    assert added.loc[0, "left"] == date(2026, 11, 21)
    assert added.loc[1, "left_airport"] == rt.AIRPORT_ASK  # the new transit row now asks
    assert added.loc[2, "kind"] == rt.KIND_UNSET  # the clinician still chooses stay or transit
    deleted = rt.apply_editor_changes(base, {"deleted_rows": [0]})
    assert deleted.empty


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


def test_quick_search_finds_towns_regions_and_countries(gaz):
    goma = gaz.search("goma")[0]
    assert (goma.country_code, goma.place, goma.kind) == ("CD", "Goma", "city")
    assert "North Kivu" in goma.where
    assert [o.kind for o in gaz.search("north kivu")][:1] == ["admin1"]
    nigeria = next(o for o in gaz.search("nigeria") if o.kind == "country")
    assert (nigeria.country_code, nigeria.place) == ("NG", "")  # whole country: no place
    assert gaz.search("g") == []  # too short to be useful


def test_quick_search_narrows_by_region_or_country_and_reads_other_languages(gaz):
    hits = gaz.search("san jose, costa")
    assert hits and all(o.country_code == "CR" for o in hits)
    assert any(o.country_code == "CH" for o in gaz.search("ginebra", "es"))


def test_a_picked_place_is_found_again_on_the_map(gaz):
    """What the search writes in the table must be read back as the same place."""
    for query in ("goma", "musanze", "addis ababa", "london, ohio", "san jose, alajuela"):
        option = gaz.search(query)[0]
        hit = gaz.find(option.country_code, option.place)
        assert hit is not None and option.place.split(",")[0] == hit.name, query
    assert gaz.search("san jose, alajuela")[0].name == "San José"  # the official spelling


def test_validation_reports_a_row_without_type():
    from travel_triage.patient import Patient

    p = Patient(age=30, sex="male", symptoms=["fever"], onset=date(2026, 11, 28), transits_asked=True)
    p.route = [Stop("RW", "Musanze", StopKind.STAY, date(2026, 11, 20), date(2026, 11, 25))]
    codes = [
        c
        for c, _ in form_problems(p, sex_chosen=True, prophylaxis_chosen=True, rows_without_kind=["Musanze"])
    ]
    assert "route_kind" in codes


def test_app_blocks_assessment_until_type_is_chosen():
    pytest.importorskip("streamlit_folium")
    from test_app_streamlit import _app, _load_demo

    at = _app()
    _load_demo(at, "ebola_hcw")
    table_now = at.session_state.route_df
    stays = table_now[table_now["kind"] == "stay"]
    assert (stays["left_airport"] == rt.AIRPORT_NA).all()  # never an empty "None" cell
    at.session_state["route_df"] = rt.append_place(
        table_now, PlaceOption("Kigali", "Rwanda", "RW", "Kigali", "city")
    )
    at.session_state["route_version"] = at.session_state.route_version + 1
    at.run()
    at.button(key="assess").click().run()
    assert not at.exception
    assert at.session_state.submitted is None
    assert any("choose stay or transit for Kigali" in m.value for m in at.markdown)
    assert any("Map precision" in m.value and "Kigali" in m.value for m in at.markdown)
