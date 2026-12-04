"""Contracts shared by locale data, offline input handling and report rendering."""

from collections import Counter
from pathlib import Path
from string import Formatter

import pytest

from outbreak_collector.enrich.diseases import DiseaseMatcher
from travel_triage.i18n import Translator, _load, _load_clinical, available_languages
from travel_triage.places import default_gazetteer
from travel_triage.reference import default_reference
from travel_triage.report import ClinicalNote, Section, to_pdf, to_text
from travel_triage.rules import assess
from travel_triage.tour import tour_patient

LANGUAGES = ("fr", "de", "it", "pl", "zh", "ar", "hi")
ROOT = Path(__file__).resolve().parents[1]


def placeholders(value):
    return Counter(
        (field, spec, conversion)
        for _, field, spec, conversion in Formatter().parse(value)
        if field is not None
    )


@pytest.mark.parametrize("lang", LANGUAGES)
def test_locale_completeness_and_formatting(lang):
    english, spanish, target = (_load(code) for code in ("en", "es", lang))
    assert lang in available_languages()
    assert set(spanish) <= target.keys()
    assert _load_clinical(lang)
    for key, source in {**spanish, **english}.items():
        assert target[key].strip(), key
        assert placeholders(target[key]) == placeholders(source), (lang, key)
        for marker in ("**", "`", "](", "\n", "|"):
            assert target[key].count(marker) == source.count(marker), (lang, key, marker)


@pytest.mark.parametrize(
    ("lang", "country", "code", "place", "canonical", "disease", "disease_id"),
    [
        ("en", "United Kingdom", "GB", "London", "London", "yellow fever report", "yellow_fever"),
        ("es", "Reino Unido", "GB", "Londres", "London", "Caso de sarampión", "measles"),
        ("fr", "Allemagne", "DE", "Bavière", "Bavaria", "Cas de fièvre jaune", "yellow_fever"),
        ("de", "Polen", "PL", "Warschau", "Warsaw", "Fall von Gelbfieber", "yellow_fever"),
        ("it", "Francia", "FR", "Parigi", "Paris", "Caso di morbillo", "measles"),
        ("pl", "Niemcy", "DE", "Monachium", "Munich", "Przypadek żółtej gorączki", "yellow_fever"),
        ("zh", "中国", "CN", "北京， 中国", "Beijing", "发现登革热病例", "dengue"),
        ("ar", "مصر", "EG", "الْقَــاهِرَة", "Cairo", "حالة حُمَّى الضَّنْك", "dengue"),
        ("hi", "भारत", "IN", "नई दिल्ली", "New Delhi", "डेंगू का मामला", "dengue"),
    ],
)
def test_country_place_and_disease_input(lang, country, code, place, canonical, disease, disease_id):
    gaz = default_gazetteer()
    assert gaz.country_code(country, lang) == code
    assert gaz.country_code(code.lower(), lang) == code
    assert (code, country) in gaz.country_options(lang)
    assert gaz.find(code, place) == gaz.find(code, canonical)
    matcher = DiseaseMatcher.from_files(
        ROOT / "config/disease_reference.csv", ROOT / "config/disease_aliases.toml"
    )
    assert [d.id for d in matcher.match(disease, lang=lang)] == [disease_id]


@pytest.mark.parametrize(
    ("english", "localized", "code"),
    [("Guangdong", "广东省", "CN"), ("Maharashtra", "महाराष्ट्र", "IN"), ("Beijing", "北京市", "CN")],
)
def test_local_region_and_city_aliases(english, localized, code):
    gaz = default_gazetteer()
    assert gaz.find(code, english) == gaz.find(code, localized)
    assert gaz.find(code, localized) is not None


def test_matcher_protects_word_boundaries_and_disease_meaning():
    matcher = DiseaseMatcher.from_files(
        ROOT / "config/disease_reference.csv", ROOT / "config/disease_aliases.toml"
    )
    assert not matcher.match("डेंगूवाला", lang="hi")
    assert not matcher.match("rage", lang="en")
    assert {d.id for d in matcher.match("暂无疟疾报告", lang="zh")} == {"malaria_pf", "malaria_pv"}
    assert not matcher.match_report("No Ebola cases have been reported.")
    assert not matcher.match("unremarkable", lang="hi")


def risk_signature(assessment):
    return (
        [
            (
                d.disease.id,
                d.level,
                d.tier,
                d.category,
                d.act_today,
                tuple(d.safety),
                [
                    (f.stop_index, f.level, f.link, f.timing, tuple(r.code for r in f.reasons))
                    for f in d.findings
                ],
            )
            for d in assessment.diseases
        ],
        [(h.rule, h.tier, h.priority) for h in assessment.host_alerts],
        assessment.hcid_screen is not None,
    )


@pytest.mark.parametrize("lang", ("es", *LANGUAGES))
def test_same_clinical_inputs_produce_identical_risk(lang):
    gaz, ref = default_gazetteer(), default_reference()
    canonical, localized = tour_patient("complete"), tour_patient("complete")
    for stop in canonical.route:
        gaz.locate(stop)
    for stop in localized.route:
        display = gaz.country_name(stop.country_code, lang)
        stop.country_code = gaz.country_code(display, lang)
        match = gaz.find(stop.country_code, stop.place)
        if match:
            stop.place = gaz.display_name(match, lang)
        gaz.locate(stop)
    baseline = assess(canonical, [], ref, country_name=gaz.country_name)
    result = assess(localized, [], ref, country_name=lambda code: gaz.country_name(code, lang))
    assert risk_signature(result) == risk_signature(baseline)


@pytest.mark.parametrize(
    ("lang", "sample"),
    [
        ("es", "Fiebre y sarampión"),
        ("pl", "Wścieklizna i gorączka"),
        ("zh", "登革热与发烧"),
        ("ar", "حمى الضنك"),
        ("hi", "डेंगू और बुखार"),
    ],
)
def test_unicode_report(lang, sample):
    pytest.importorskip("fpdf")
    pytest.importorskip("uharfbuzz")
    note = ClinicalNote(sample, "2026-11-30", [Section(sample, [sample] * 3)], sample, lang)
    assert sample in to_text(note)
    pdf = to_pdf(note)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1500
    assert f"/Lang ({'zh-CN' if lang == 'zh' else lang})".encode() in pdf


def test_direction():
    assert Translator("ar").direction == "rtl"
    assert all(Translator(lang).direction == "ltr" for lang in LANGUAGES if lang != "ar")


def test_switching_language_keeps_route_codes_and_localizes_assessment():
    pytest.importorskip("streamlit_folium")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=120).run()
    assert at.selectbox(key="lang").value == "en"
    at.radio(key="view").set_value("assess").run()
    at.session_state["show_all_demos"] = True  # extra cases: Advanced settings only
    at.run()  # the group list changes first, then a group can be chosen
    at.session_state["demo_group"] = "more"
    at.run()
    at.sidebar.selectbox(key="demo_choice").set_value("dengue_delayed").run()
    next(button for button in at.sidebar.button if button.label == "Load demo").click().run()
    countries = at.session_state.route_df["country"].tolist()
    at.selectbox(key="lang").set_value("ar").run()
    assert at.session_state.route_df["country"].tolist() == countries
    at.button(key="assess").click().run()
    assert not at.exception
    assert any("حمى الضنك" in m.value for m in at.markdown if "tt-card high" in m.value)
    assert any("direction: rtl" in m.value for m in at.markdown)
    assert any("حمى الضنك" in note.value for note in at.code)


def test_clinical_translation_covers_every_disease_and_display_field():
    ref = default_reference()
    fields = (
        "name",
        "transmission",
        "key_symptoms",
        "incubation_typical",
        "endemic_regions",
        "seasonality",
        "suggested_tests",
        "red_flag",
        "followup_questions",
        "verification_notes",
    )
    for lang in LANGUAGES:
        expected = {
            f"disease.{d.id}.{field}" for d in ref.diseases.values() for field in fields if getattr(d, field)
        }
        # Resistance notes (config/amr_reference.toml): what is known and what to do.
        expected |= {f"amr.{n.id}.{field}" for n in ref.amr_notes for field in ("finding", "action")}
        assert expected == _load_clinical(lang).keys()
        assert all(_load_clinical(lang)[key].strip() for key in expected)


def test_translator_localizes_structured_reason_values_by_default():
    t = Translator("ar", reference=default_reference())
    assert "حمى" in t("reason.symptoms_match", symptoms=["fever"])
    assert "fever" not in t("reason.symptoms_match", symptoms=["fever"])
    assert "البعوض" in t("reason.exposure_match", exposures=["mosquito"])


@pytest.mark.parametrize(
    ("city", "region", "precision", "expected"),
    [
        (None, None, "country", "Italien"),
        (None, "Lazio", "admin1", "Lazio, Italien"),
        ("Rome", "Lazio", "city", "Rome, Italien"),
    ],
)
def test_compact_alert_labels_show_the_localized_country_once(city, region, precision, expected):
    from travel_triage.alerts import AlertPlace

    gazetteer = default_gazetteer()
    place = AlertPlace("IT", "Italy", region, city, None, None, precision)
    assert place.display_label(lambda code: gazetteer.country_name(code, "de"), compact=True) == expected
