"""House style: text shown on its own (label, chip, badge, table cell) starts
with a capital letter; the same word inside a sentence stays lower case."""

import pytest

from travel_triage.i18n import Translator, available_languages, cap
from travel_triage.reference import default_reference


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("checked 2 h ago", "Checked 2 h ago"),
        ("avoid NSAIDs until dengue excluded", "Avoid NSAIDs until dengue excluded"),  # rest keeps its case
        ("¿viajó?", "¿Viajó?"),  # Spanish opening mark
        ("**dengue** here", "**Dengue** here"),  # Markdown bold
        ("  low", "  Low"),
        ("3 days", "3 days"),  # starts with a number: unchanged
        ("活跃", "活跃"),  # scripts without capitals: unchanged
        ("Already fine", "Already fine"),
        ("", ""),
    ],
)
def test_cap(text, expected):
    assert cap(text) == expected


STANDALONE = [
    "sidebar.never",
    "tag.outbreak",
    "tag.endemic",
    "tag.must_not_miss",
    "route.stay",
    "route.transit",
    "gp.flag.H",
    "gp.flag.L",
    "gp.cited_rows",
    "note.none_recorded",
    "world.tile_countries",
    *(f"authority.{a}" for a in ("official_agency", "government_advisory", "secondary", "news")),
    *(f"status.{s}" for s in ("active", "closed", "historical", "unknown")),
    *(f"basis.{b}" for b in ("country_source", "country_text", "region_text", "city_text", "none")),
]


@pytest.mark.parametrize("lang", sorted(available_languages()))
def test_standalone_labels_start_with_a_capital_in_every_language(lang):
    t = Translator(lang)
    for key in STANDALONE:
        first = next((ch for ch in t.cap(key) if ch.isalpha()), "")
        assert not first.islower(), (lang, key, t.cap(key))
    assert t.cap("sidebar.updated", age="2 h")[0] != "c"


def test_reference_fields_are_capitalised_but_typical_incubation_stays_inline():
    ref = default_reference()
    t = Translator("en", reference=ref)
    dengue = ref.diseases["dengue"]
    assert t.disease_field(dengue, "red_flag")[0].isupper()
    assert t.disease_field(dengue, "suggested_tests")[0].isupper()
    strongy = ref.diseases["strongy"]
    assert t.disease_field(strongy, "incubation_typical") == strongy.incubation_typical
