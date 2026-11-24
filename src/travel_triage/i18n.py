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
from functools import lru_cache
from pathlib import Path

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANGUAGE = "en"


@lru_cache(maxsize=None)
def _load(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def available_languages() -> dict[str, str]:
    """{code: language name}, e.g. {"en": "English", "es": "Español"}."""
    return {p.stem: _load(p.stem).get("_language_name", p.stem) for p in sorted(LOCALES_DIR.glob("*.json"))}


class _SafeDict(dict):
    def __missing__(self, key):          # a missing parameter shows as {name}, never crashes
        return "{" + key + "}"


class Translator:
    def __init__(self, lang: str = DEFAULT_LANGUAGE, label_lookup=None):
        self.lang = lang
        self._strings = {**_load(DEFAULT_LANGUAGE), **_load(lang)}
        # Optional function turning ids into labels, e.g. "retro_orbital" -> "Pain behind the eyes"
        self._label = label_lookup or (lambda kind, value: value)

    def __call__(self, key: str, **params) -> str:
        text = self._strings.get(key, key)
        if not params:
            return text
        rendered = {k: self._fmt(k, v) for k, v in params.items()}
        return text.format_map(_SafeDict(rendered))

    def _fmt(self, name: str, value) -> str:
        if isinstance(value, (list, tuple, set)):
            kind = {"symptoms": "symptom", "exposures": "exposure"}.get(name)
            items = [self._label(kind, v) if kind else str(v) for v in value]
            return ", ".join(items)
        if name == "confidence":
            return self._strings.get(f"confidence.{value}", str(value))
        return str(value)

    def reason(self, r) -> str:
        return self(f"reason.{r.code}", **r.params)

    def followup(self, f) -> str:
        return self(f"followup.{f.code}", **f.params)

    def label(self, kind: str, option_id: str, default: str) -> str:
        """Translated label of a symptom/exposure/vaccine, falling back to config."""
        return self._strings.get(f"{kind}.{option_id}", default)
