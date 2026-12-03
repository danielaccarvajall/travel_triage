"""User-facing text, one JSON file per language in ``locales/``.

Why not hard-code English strings? Keeping every sentence in one file per
language means adding Spanish (or any language) is a translation job, not a
programming job: copy ``en.json`` to ``es.json`` and translate the values.
Missing keys fall back to English, so a partial translation still works.

The risk engine returns *codes* with parameters (e.g. ``timing_too_late``,
``{"stop": "Lagos", "last": 40}``), and this module turns them into sentences.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANGUAGE = "en"


@cache
def _load(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


@cache
def _load_clinical(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / "clinical" / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def available_languages() -> dict[str, str]:
    """{code: language name}, e.g. {"en": "English", "es": "Español"}."""
    return {p.stem: _load(p.stem).get("_language_name", p.stem) for p in sorted(LOCALES_DIR.glob("*.json"))}


def cap(text: str) -> str:
    """Capitalise the first letter of a text shown on its own.

    House style is sentence case: a label, chip, badge, table cell or
    stand-alone line starts with a capital letter, and the rest keeps its own
    case (so "NSAIDs" or "P. falciparum" are untouched). The same word stays
    lower case when it sits inside a sentence or in brackets, which is why the
    locale files keep it lower case and the capital is added where the text is
    shown. Scripts without capitals (Arabic, Chinese, Hindi) are unchanged.
    """
    for i, ch in enumerate(text):
        if ch.isalpha():
            return text[:i] + ch.upper() + text[i + 1 :] if ch.islower() else text
        if not ch.isspace() and ch not in '*_"(\u00bf\u00a1':  # skip ¿ ¡ ( " * _; stop at a digit or symbol
            return text
    return text


class _SafeDict(dict):
    def __missing__(self, key):  # a missing parameter shows as {name}, never crashes
        return "{" + key + "}"


class Translator:
    def __init__(self, lang: str = DEFAULT_LANGUAGE, label_lookup=None, reference=None):
        self.lang = lang
        self._strings = {**_load(DEFAULT_LANGUAGE), **_load(lang), **_load_clinical(lang)}
        vocab = {"symptom": reference.symptoms, "exposure": reference.exposures} if reference else {}

        def option_label(kind, value):
            option = vocab.get(kind, {}).get(value)
            return self.label(kind, value, option.label if option else value)

        self._label = label_lookup or option_label

        self._disease_ids = {d.name: d.id for d in reference.diseases.values()} if reference else {}
        self._vaccine_ids = {v.label: v.id for v in reference.vaccines.values()} if reference else {}
        names = sorted(self._disease_ids, key=len, reverse=True)
        self._disease_pattern = (
            re.compile(r"(^|, )(" + "|".join(map(re.escape, names)) + r")(?=, |$)") if names else None
        )

    @property
    def direction(self) -> str:
        return "rtl" if self.lang == "ar" else "ltr"

    def disease(self, disease_id: str | None, default: str = "") -> str:
        return self._strings.get(f"disease.{disease_id}.name", default)

    def disease_field(self, disease, field: str) -> str:
        """A reference-table field (red flag, tests, symptoms...).

        Text fields are shown on their own, so they start with a capital. The
        typical incubation ("years", "7-14") is used inside a sentence, so it
        keeps its case.
        """
        value = self._strings.get(f"disease.{disease.id}.{field}", getattr(disease, field))
        return cap(value) if isinstance(value, str) and field != "incubation_typical" else value

    def amr_field(self, note, field: str) -> str:
        """A resistance note's text (config/amr_reference.toml), translated where a draft exists."""
        return cap(self._strings.get(f"amr.{note.id}.{field}", getattr(note, field)))

    def cap(self, key: str, **params) -> str:
        """``self(key)`` for a label shown on its own: first letter capitalised (see ``cap``)."""
        return cap(self(key, **params))

    def _disease_names(self, value: str) -> str:
        if self._disease_pattern is None:
            return value
        return self._disease_pattern.sub(lambda m: m[1] + self.disease(self._disease_ids[m[2]], m[2]), value)

    def __call__(self, key: str, **params) -> str:
        text = self._strings.get(key, key)
        if not params:
            return text
        rendered = {k: self._fmt(k, v) for k, v in params.items()}
        return text.format_map(_SafeDict(rendered))

    def _fmt(self, name: str, value) -> str:
        if name in {"disease", "diseases", "off_season"}:
            if isinstance(value, (list, tuple, set)):
                return ", ".join(self._disease_names(str(item)) for item in value)
            return self._disease_names(str(value))
        if name in {"vaccine", "vaccines"}:

            def vaccine(item):
                return self.label("vaccine", self._vaccine_ids.get(item, item), item)

            return ", ".join(map(vaccine, value)) if isinstance(value, (list, tuple, set)) else vaccine(value)
        if name == "criteria":  # possible-VHF criteria met (rules.HcidScreen.met)
            items = value if isinstance(value, (list, tuple, set)) else [value]
            return "; ".join(self._strings.get(f"vhf.criterion.{c}", str(c)) for c in items)
        if isinstance(value, (list, tuple, set)):
            kind = {"symptoms": "symptom", "exposures": "exposure"}.get(name)
            items = [self._label(kind, v) if kind else str(v) for v in value]
            return ", ".join(items)
        if name == "authority":
            return self._strings.get(f"authority.{value}", str(value))
        return str(value)

    def reason(self, r) -> str:
        return self(f"reason.{r.code}", **r.params)

    def followup(self, f) -> str:
        return self(f"followup.{f.code}", **f.params)

    def label(self, kind: str, option_id: str, default: str) -> str:
        """Translated label of a symptom/exposure/vaccine, falling back to config."""
        return self._strings.get(f"{kind}.{option_id}", default)
