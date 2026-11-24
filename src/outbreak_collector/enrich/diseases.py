"""Recognise diseases of the reference table in free text.

Why a dictionary and not a machine-learning model? The list of diseases is
short (29) and fixed by the clinical table, the vocabulary of official reports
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
import unicodedata
from dataclasses import dataclass
from pathlib import Path


def normalise(text: str) -> str:
    """Lower-case and strip accents so "Côte" == "cote"."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("’", "'").lower()


@dataclass(frozen=True)
class Disease:
    id: str
    name: str


class DiseaseMatcher:
    def __init__(self, diseases: dict[str, Disease], aliases: dict[str, list[str]]):
        self.diseases = diseases
        unknown = set(aliases) - set(diseases)
        if unknown:
            raise ValueError(f"Aliases for diseases not in the table: {sorted(unknown)}")
        # One regex per alias; whole-word match, longest aliases first so that
        # "hepatitis e" is not swallowed by a shorter overlapping term.
        pairs = [(alias, did) for did, words in aliases.items() for alias in words]
        pairs.sort(key=lambda p: -len(p[0]))
        # Each entry: (compiled regex, disease id, match on original text?)
        self._patterns: list[tuple[re.Pattern, str, bool]] = []
        for alias, did in pairs:
            if alias.isupper():
                # Acronyms ("TBE", "MERS", "CCHF") match case-sensitively, so
                # ordinary words are never mistaken for them.
                pat = re.compile(rf"(?<![\w-]){re.escape(alias)}(?![\w-])")
                self._patterns.append((pat, did, True))
            else:
                pat = re.compile(rf"(?<!\w){re.escape(normalise(alias))}(?!\w)")
                self._patterns.append((pat, did, False))

    @classmethod
    def from_files(cls, table_csv: Path, aliases_toml: Path) -> "DiseaseMatcher":
        with open(table_csv, newline="", encoding="utf-8") as fh:
            diseases = {row["id"]: Disease(row["id"], row["disease"]) for row in csv.DictReader(fh)}
        with open(aliases_toml, "rb") as fh:
            aliases = tomllib.load(fh)["aliases"]
        return cls(diseases, aliases)

    def _find(self, text: str) -> list[str]:
        if not text:
            return []
        norm = normalise(text)
        found: list[str] = []
        for pat, did, case_sensitive in self._patterns:
            haystack = text if case_sensitive else norm
            if did not in found and pat.search(haystack):
                found.append(did)
        return found

    def match(self, title: str, body: str = "") -> list[Disease]:
        ids = self._find(title) or self._find(body)
        return [self.diseases[i] for i in ids]

    def mentions(self, text: str) -> bool:
        """True if the text names any disease (used to filter place names)."""
        return bool(self._find(text))
