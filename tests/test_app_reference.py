"""Consistency of the app's configuration files and translations."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from travel_triage.i18n import LOCALES_DIR, Translator, available_languages
from travel_triage.places import default_gazetteer
from travel_triage.reference import load_reference

SRC = Path(__file__).resolve().parents[1] / "src" / "travel_triage"


@pytest.fixture(scope="module")
def ref():
    return load_reference()


def test_every_disease_has_compatible_symptoms(ref):
    for did in ref.diseases:
        assert ref.compatible_symptoms(did), f"no symptom of the vocabulary matches {did}"


def test_endemic_countries_are_real_iso_codes(ref):
    known = set(default_gazetteer().countries)
    for did, area in ref.endemic.items():
        assert not (area.countries - known), (did, area.countries - known)
        assert area.partial <= area.countries | known


def test_followup_questions_are_split(ref):
    assert ref.diseases["malaria_pf"].followup_list() == [
        "Took chemoprophylaxis?", "Rural/overnight stays?", "Bed nets?"]


def _codes_in(path: Path, pattern: str) -> set[str]:
    return set(re.findall(pattern, path.read_text(encoding="utf-8")))


def test_every_reason_and_followup_has_english_text():
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    reasons = _codes_in(SRC / "rules.py", r'Reason\(\s*"(\w+)"') | {"timing_ok", "timing_too_late",
                                                                    "timing_too_early"}
    followups = _codes_in(SRC / "followup.py", r'FollowUp\(\s*"(\w+)"')
    assert reasons and followups
    missing = {f"reason.{c}" for c in reasons} | {f"followup.{c}" for c in followups}
    missing -= set(en)
    assert not missing, missing


def test_translations_only_use_known_keys(ref):
    """A translation may only contain English keys, or labels of config vocabularies."""
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    labels = ({f"symptom.{k}" for k in ref.symptoms} | {f"exposure.{k}" for k in ref.exposures}
              | {f"vaccine.{k}" for k in ref.vaccines})
    for lang in available_languages():
        other = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        unknown = set(other) - set(en) - labels
        assert not unknown, (lang, unknown)


def test_spanish_translates_every_sentence():
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    es = json.loads((LOCALES_DIR / "es.json").read_text(encoding="utf-8"))
    assert set(en) <= set(es), set(en) - set(es)
    for key, text in en.items():   # same {placeholders} in both languages
        assert set(re.findall(r"\{(\w+)\}", text)) == set(re.findall(r"\{(\w+)\}", es[key])), key


def test_translator_formats_lists_and_missing_params():
    t = Translator("en", label_lookup=lambda kind, v: v.upper())
    assert t("reason.symptoms_match", symptoms=["fever", "rash"]) == "Compatible symptoms: FEVER, RASH."
    assert "{stop}" in t("reason.airside_transit")           # missing parameter does not crash
    assert t("no.such.key") == "no.such.key"
