"""Recognise diseases of the reference table in free text.

Why a dictionary and not a machine-learning model? The list of diseases is
short (38) and fixed by the clinical table, the vocabulary of official reports
is very regular, and a dictionary is transparent: you can always explain *why*
an alert was tagged "dengue". The aliases live in config/disease_aliases.toml.

Rule: look in the title first. If the title names one or more diseases, use
only those. Only if the title names none do we look in the body. This avoids
tagging a dengue report as "malaria" just because the text says "unlike
malaria...".
"""

from __future__ import annotations

import csv
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from travel_triage.i18n import Translator, available_languages
from travel_triage.textmatch import is_han, is_word, normalise


@dataclass(frozen=True)
class Disease:
    id: str
    name: str


class DiseaseMatcher:
    def __init__(
        self,
        diseases: dict[str, Disease],
        aliases: dict[str, list[str]],
        localized_aliases: dict[str, dict[str, list[str]]] | None = None,
    ):
        self.diseases = diseases
        localized_aliases = localized_aliases or {}
        dictionaries = [(None, aliases), *localized_aliases.items()]
        unknown = {did for _, dictionary in dictionaries for did in dictionary} - set(diseases)
        if unknown:
            raise ValueError(f"Aliases for diseases not in the table: {sorted(unknown)}")
        # Longest first so that a more specific name is listed before a short alias.
        pairs = list(
            dict.fromkeys(
                (alias, did, locale)
                for locale, dictionary in dictionaries
                for did, words in dictionary.items()
                for alias in words
            )
        )
        pairs.sort(key=lambda p: -len(p[0]))
        self._patterns: list[tuple[re.Pattern, str, bool, bool, bool, str | None]] = []
        for alias, did, locale in pairs:
            case_sensitive = alias.isupper()
            needle = normalise(alias, case_sensitive=case_sensitive)
            if needle:
                self._patterns.append(
                    (
                        re.compile(re.escape(needle)),
                        did,
                        case_sensitive,
                        is_han(needle[0]),
                        is_han(needle[-1]),
                        locale,
                    )
                )

    def _match_mentions(self, text: str, lang: str | None):
        normalised = normalise(text)
        original_case = normalise(text, case_sensitive=True)
        for pattern, did, case_sensitive, han_start, han_end, locale in self._patterns:
            if locale and lang and locale != lang:
                continue
            haystack = original_case if case_sensitive else normalised
            for match in pattern.finditer(haystack):
                start, end = match.span()
                if not han_start and start:
                    before = haystack[start - 1]
                    if is_word(before) and not is_han(before) or case_sensitive and before == "-":
                        continue
                if not han_end and end < len(haystack):
                    after = haystack[end]
                    if is_word(after) and not is_han(after) or case_sensitive and after == "-":
                        continue
                yield did, haystack, match

    @classmethod
    def from_files(cls, table_csv: Path, aliases_toml: Path) -> DiseaseMatcher:
        with open(table_csv, newline="", encoding="utf-8") as fh:
            diseases = {row["id"]: Disease(row["id"], row["disease"]) for row in csv.DictReader(fh)}
        with open(aliases_toml, "rb") as fh:
            data = tomllib.load(fh)
        localized = data.get("multilingual", {})
        if localized:
            for lang in available_languages().keys() - {"en"}:
                t = Translator(lang)
                entries = localized.setdefault(lang, {})
                for disease_id in diseases:
                    name = t.disease(disease_id)
                    if name:
                        short = re.split(r"\s*[(（]", name, maxsplit=1)[0]
                        values = entries.setdefault(disease_id, [])
                        values.append(name)
                        if short != name:
                            values.append(short)
        return cls(diseases, data["aliases"], localized)

    def _find(self, text: str, lang: str | None) -> list[str]:
        if not text:
            return []
        return list(dict.fromkeys(did for did, _, _ in self._match_mentions(text, lang)))

    def match(self, title: str, body: str = "", *, lang: str | None = None) -> list[Disease]:
        ids = self._find(title, lang) or self._find(body, lang)
        return [self.diseases[i] for i in ids]

    def match_report(self, title: str, body: str = "", *, lang: str = "en") -> list[Disease]:
        """Find disease mentions outside explicit negation or hypothetical wording."""
        # Keep the existing preference for disease mentions in the title.
        text = title if self._find(title, lang) else body
        found = []
        for disease_id, haystack, mention in self._match_mentions(text, lang):
            if disease_id in found:
                continue
            before = normalise(haystack[: mention.start()])
            after = normalise(haystack[mention.end() :])

            if re.search(r"\bno\s+$", before) and re.match(r"\s+cases?\b", after):
                continue
            if re.search(r"\bhypothetical\s+$", before):
                continue
            if re.search(r"\bruled out\s+(?:a\s+)?(?:suspected\s+)?case of\s+$", before):
                continue
            found.append(disease_id)

        return [self.diseases[disease_id] for disease_id in found]

    def mentions(self, text: str, *, lang: str = "en") -> bool:
        """True if the text names any disease (used to filter place names)."""
        return bool(self._find(text, lang))
