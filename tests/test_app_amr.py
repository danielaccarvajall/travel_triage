"""Antimicrobial resistance: reference notes on the cards, report signals and the CPE check."""

from __future__ import annotations

import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from app_helpers import alert, patient, stop

from travel_triage import amr
from travel_triage.followup import follow_ups
from travel_triage.i18n import Translator
from travel_triage.mapview import build_map
from travel_triage.reference import load_reference
from travel_triage.report import audit_text, build_note, to_text
from travel_triage.rules import Level, assess

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def card(result, disease_id):
    return next(d for d in result.diseases if d.disease.id == disease_id)


def note_ids(result, disease_id):
    return [r.note.id for r in card(result, disease_id).resistance]


# -- the reference table -------------------------------------------------------------------


def test_table_loads_and_every_row_has_source_and_year(ref):
    assert len(ref.amr_notes) >= 8
    for n in ref.amr_notes:
        assert n.disease in ref.diseases
        assert n.source and n.source_url.startswith("https://")
        assert 2000 <= n.year <= 2026


def test_table_rejects_unknown_disease_and_bad_country(tmp_path):
    raw = (ROOT / "config/amr_reference.toml").read_text(encoding="utf-8")
    bad = tmp_path / "amr.toml"
    bad.write_text(raw.replace('disease = "typhoid"', 'disease = "typhus"', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown disease"):
        amr.load_notes(bad, set(load_reference().diseases))
    bad.write_text(raw.replace('countries = ["PK"]', 'countries = ["Pakistan"]', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="ISO alpha-2"):
        amr.load_notes(bad)


def test_every_note_is_translated_in_the_clinical_locales():
    ids = [n["id"] for n in tomllib.loads((ROOT / "config/amr_reference.toml").read_text())["note"]]
    for lang in ("es", "fr", "de", "it", "pl", "zh", "ar", "hi"):
        t = Translator(lang)
        for i in ids:
            assert t(f"amr.{i}.finding") != f"amr.{i}.finding", (lang, i)
            assert t(f"amr.{i}.action") != f"amr.{i}.action", (lang, i)


# -- notes on the disease cards --------------------------------------------------------------


def test_artemisinin_note_after_rwanda(ref):
    r = assess(patient([stop("RW", 30, 12, place="Kigali")]), [], ref)
    d = card(r, "malaria_pf")
    assert d.level == Level.HIGH
    assert note_ids(r, "malaria_pf") == ["pf_artemisinin_africa"]
    note = d.resistance[0]
    assert note.places == ["Kigali"] and note.stop_indices == [0]
    # Audit: the stay, then the table row with its source and year.
    assert [a.kind for a in note.audit] == ["travel", "rule"]
    assert note.audit[-1].params["source"] == "WHO" and note.audit[-1].params["year"] == 2025
    # Readable at a glance: the matched country by name and how many the row lists, no ISO codes.
    line = audit_text(note.audit[-1], Translator("en"))
    assert line.startswith("Matched: RW (1 of 4 countries listed by WHO, 2025)")


def test_audit_line_names_the_matched_country(ref):
    from travel_triage.places import default_gazetteer

    gaz = default_gazetteer()
    p = patient([stop("TH", 30, 12)], exposures=["rural", "mosquito"])
    r = assess(p, [], ref, country_name=gaz.country_name)
    note = next(x for d in r.diseases for x in d.resistance if x.note.id == "pf_artemisinin_mekong")
    line = audit_text(note.audit[-1], Translator("en"))
    assert line.startswith("Matched: Thailand (1 of 5 countries listed by WHO") and "KH, LA" not in line


def test_no_note_where_no_resistance_is_listed(ref):
    r = assess(patient([stop("NG", 30, 12)]), [], ref)
    assert card(r, "malaria_pf").level == Level.HIGH
    assert note_ids(r, "malaria_pf") == []


def test_eritrea_has_a_drug_and_a_diagnostic_note_drug_first(ref):
    r = assess(patient([stop("ER", 30, 12)]), [], ref)
    kinds = [x.note.kind for x in card(r, "malaria_pf").resistance]
    assert kinds == ["drug", "diagnostic"]


def test_xdr_typhoid_note_after_pakistan(ref):
    r = assess(patient([stop("PK", 30, 12)], symptoms=["fever", "headache", "abdominal_pain"]), [], ref)
    d = card(r, "typhoid")
    assert d.level != Level.NOT_FLAGGED
    assert note_ids(r, "typhoid") == ["typhoid_xdr_pakistan"]


def test_note_only_for_the_stops_that_matched(ref):
    # Two stays: the note names Pakistan only, not the Thai stay.
    route = [stop("TH", 40, 30), stop("PK", 30, 12, place="Karachi")]
    r = assess(patient(route, symptoms=["fever", "headache", "abdominal_pain"]), [], ref)
    notes = card(r, "typhoid").resistance
    assert [n.places for n in notes] == [["Karachi"]]


def test_airport_only_transit_gets_no_note(ref):
    from travel_triage.patient import StopKind

    route = [stop("CD", 30, 12, place="Goma"), stop("ET", 12, 12, kind=StopKind.TRANSIT, left_airport=False)]
    r = assess(patient(route, exposures=["healthcare"]), [], ref)
    assert card(r, "malaria_pf").level == Level.HIGH
    assert note_ids(r, "malaria_pf") == []


def test_set_aside_disease_gets_no_note(ref):
    # Left Rwanda two years ago: falciparum is set aside on timing, so no note.
    r = assess(patient([stop("RW", 760, 740)]), [], ref)
    d = card(r, "malaria_pf")
    assert d.level == Level.NOT_FLAGGED and d.resistance == []


def test_notes_never_change_level_or_tier(ref):
    p = patient([stop("RW", 30, 12)])
    with_notes = assess(p, [], ref)
    without = assess(p, [], replace(ref, amr_notes=()))
    a, b = card(with_notes, "malaria_pf"), card(without, "malaria_pf")
    assert a.resistance and not b.resistance
    assert (a.level, a.tier) == (b.level, b.tier)


# -- recent reports that mention resistance ---------------------------------------------------


def test_report_title_mentioning_resistance_is_a_signal(ref):
    a = replace(alert("typhoid", "PK"), title="Extensively drug-resistant typhoid in Sindh, Pakistan")
    plain = replace(alert("typhoid", "PK", alert_id=2), title="Typhoid fever - Pakistan")
    r = assess(patient([stop("PK", 30, 12)], symptoms=["fever", "headache"]), [a, plain], ref)
    signals = card(r, "typhoid").resistance_signals
    assert [s.title for s in signals] == [a.title]
    assert signals[0].authority == "official_agency"


@pytest.mark.parametrize(
    ("title", "hit"),
    [
        ("XDR typhoid cases rise", True),
        ("MDR-TB outbreak", True),
        ("Carbapenem-resistant Klebsiella in hospital", True),
        ("Resistance to artemisinin spreads", True),
        ("Dengue in Bangladesh", False),
        ("Hamdryad: residents stage resistance march", False),
    ],
)
def test_signal_words(title, hit):
    assert bool(amr.SIGNAL.search(title)) is hit


# -- CPE screening after a hospital stay abroad -------------------------------------------------


def test_cpe_check_when_admitted_abroad(ref):
    p = patient([stop("IN", 40, 20, place="Delhi")], exposures=["hospital_abroad"])
    r = assess(p, [], ref)
    cpe = [h for h in r.host_alerts if h.rule == "cpe_screen"]
    assert len(cpe) == 1
    h = cpe[0]
    assert h.tier == 2 and h.params["places"] == "Delhi"
    assert [a.kind for a in h.audit] == ["triage", "travel", "rule"]
    assert "gov.uk" in h.source


def test_no_cpe_check_without_the_exposure(ref):
    r = assess(patient([stop("IN", 40, 20)]), [], ref)
    assert not any(h.rule == "cpe_screen" for h in r.host_alerts)


def test_follow_up_asks_about_hospital_abroad_until_asked(ref):
    p = patient([stop("IN", 40, 20)], exposures_asked=False)
    codes = [f.code for f in follow_ups(p, assess(p, [], ref), ref)]
    assert "ask_hospital_abroad" in codes
    p = patient([stop("IN", 40, 20)], exposures_asked=True)
    assert "ask_hospital_abroad" not in [f.code for f in follow_ups(p, assess(p, [], ref), ref)]


def test_free_text_reads_hospital_abroad():
    from travel_triage.freetext import extract

    found = extract("He was hospitalised abroad in Delhi after a fall")
    assert any(f.kind == "exposure" and f.value == "hospital_abroad" for f in found)


# -- where it is shown: note export and map -------------------------------------------------------


def test_world_map_outlines_resistance_countries(ref):
    from travel_triage.mapview import amr_by_country, build_world_map

    by = amr_by_country(ref.amr_notes)
    assert {"RW", "PK", "TH"} <= set(by) and "*" not in by
    assert [n.id for n in by["ER"]] == ["pf_artemisinin_africa", "pf_hrp2_deletion_horn"]
    for lang, dark in (("en", False), ("es", True)):
        t = Translator(lang)
        html = build_world_map([], ref, t, tiles=False, dark=dark).get_root().render()
        assert "tt-amr" in html and t("amr.map_note") in html
    # Hatching, not a filled shape: reports keep their own colour on top.
    assert "StripePattern" in html or "L.StripePattern" in html or "stripe" in html.lower()
    # A country with both a report and a resistance note shows both in one popup.
    report = alert("typhoid", "PK")
    both = build_world_map([report], ref, Translator("en"), tiles=False).get_root().render()
    assert "XDR" in both and "typhoid in PK" in both
    plain = build_world_map([], ref, Translator("en"), tiles=False, amr_layer=False).get_root().render()
    assert "tt-amr" not in plain


def test_world_map_popups_are_structured_and_resistance_explains_itself(ref):
    """The click popup of a country: a fixed header, known resistance first in its own block,
    then every report grouped by disease (none cut), inside a body that scrolls. Hovering a
    hatched country says what the resistance means, not only that there is one."""
    from travel_triage.mapview import build_world_map

    t = Translator("en")
    reports = [alert("dengue", "BR", days, alert_id=days) for days in range(1, 9)] + [
        alert("zika", "BR", 3, alert_id=99)
    ]
    html = build_world_map(reports, ref, t, tiles=False, dark=True).get_root().render()
    assert ".tt-pop-body{max-height:290px;overflow-y:auto" in html
    head = html.index("tt-pop-head")
    resistance = html.index(t.cap("map.pop_resistance", n=1), head)
    outbreaks = html.index(t.cap("map.pop_reports", n=9), head)
    assert resistance < outbreaks  # resistance first, in its own block
    assert html.count("dengue in BR") == 8  # every report, none hidden
    assert "dengue <span class='tt-pop-muted'>(8)</span>" in html.replace("Dengue", "dengue")
    # Hover: what the violet hatching means, per disease, and how to see more.
    assert t.cap("map.amr_known") in html and t("amr.kind.drug") in html and t.cap("map.pop_click") in html
    # A hatched country without reports: same layout, with what to do and a linked source.
    assert t.cap("map.pop_action") in html and "who.int" in html


@pytest.mark.parametrize("lang", ["en", "es", "ar"])
def test_note_and_map_show_resistance(ref, lang):
    t = Translator(lang)
    p = patient([stop("RW", 30, 12, place="Kigali", lat=-1.95, lon=30.06)], exposures=["hospital_abroad"])
    r = assess(p, [], ref)
    text = to_text(build_note(p, r, [], t, ref))
    assert t("amr.title") in text and "2025" in text
    assert t("host.cpe_screen", places="Kigali") in text
    html = build_map(p, r, [], ref, t, tiles=False).get_root().render()
    assert "#6D3FB5" in html
