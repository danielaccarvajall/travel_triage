"""Local gazetteer: turns "Lagos, NG" into coordinates without any web call.

Reads ``data/places.csv.gz`` (built by scripts/build_app_geodata.py from
GeoNames). A web geocoder would learn where the patient travelled; this file
keeps that on the server running the app.
"""

from __future__ import annotations

import csv
import difflib
import gzip
import json
import re
import tomllib
import unicodedata
from dataclasses import dataclass
from functools import cache, lru_cache
from hashlib import sha256
from pathlib import Path

from .patient import Stop
from .reference import PROJECT_ROOT
from .textmatch import name_key as key

PLACES_FILE = PROJECT_ROOT / "data" / "places.csv.gz"
ALIASES_FILE = PROJECT_ROOT / "config" / "place_aliases.toml"
FUZZY_CUTOFF = 0.84  # "Bogtoa" -> "Bogota"; the app always shows what a typed name was read as
WORLD_FILE = PROJECT_ROOT / "data" / "world_countries.geojson"


_ADMIN_SUFFIX = re.compile(r" (region|province|state|governorate|department|district|county|prefecture)$")


@cache
def _territories(lang: str):
    from babel import Locale

    return Locale.parse("zh_Hans" if lang == "zh" else lang).territories


def _one_edit(a: str, b: str) -> bool:
    """True if b is a, give or take one swapped pair, one missing, extra or wrong letter."""
    if a == b:
        return True
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i in range(len(a)) if a[i] != b[i]), len(a))
    return a[i:] == b[i + 1 :]


@dataclass(frozen=True)
class Place:
    kind: str  # "country", "admin1" or "city"
    country_code: str
    name: str
    admin1: str
    lat: float
    lon: float
    population: int
    elevation_m: int | None = None  # GeoNames elevation or DEM; None for regions/countries


class Gazetteer:
    def __init__(self, places: list[Place], names=None):
        self.countries: dict[str, Place] = {}
        self._country_index: dict[str, dict[str, str]] = {}
        self._by_name: dict[tuple[str, str], list[Place]] = {}
        for p in places:
            if p.kind == "country":
                self.countries[p.country_code] = p
            else:
                canonical_names = {key(p.name)}
                if p.kind == "admin1":  # "Mecca Region" is also found as "Mecca"
                    canonical_names.add(_ADMIN_SUFFIX.sub("", key(p.name)))
                for n in canonical_names:
                    self._by_name.setdefault((p.country_code, n), []).append(p)
        for lst in self._by_name.values():
            # cities before regions with the same name, then larger first
            lst.sort(key=lambda p: (p.kind != "city", -p.population))
        self._names_by_country: dict[str, list[str]] = {}
        for cc, n in self._by_name:
            self._names_by_country.setdefault(cc, []).append(n)
        self._alternatives: dict[tuple[str, str], list[Place]] = {}
        self._display: dict[tuple[Place, str], str] = {}
        self._admin_keys: dict[tuple[str, str], set[str]] = {}
        for place, alternatives in (names or {}).items():
            for lang, name, preferred in alternatives:
                self._alternatives.setdefault((place.country_code, key(name)), []).append(place)
                if preferred:
                    self._display.setdefault((place, lang), name)
                if place.kind == "admin1":
                    self._admin_keys.setdefault((place.country_code, place.name), set()).add(key(name))
        for hits in self._alternatives.values():
            hits.sort(key=lambda p: (p.kind != "city", -p.population))
        self.aliases: dict[tuple[str, str], dict] = {}
        if ALIASES_FILE.exists():
            with open(ALIASES_FILE, "rb") as fh:
                for cc, names in tomllib.load(fh).get("aliases", {}).items():
                    for name, spec in names.items():
                        self.aliases[(cc, key(name))] = spec

    @classmethod
    def from_file(cls, path: Path = PLACES_FILE) -> Gazetteer:
        places = []
        translated = {}
        sidecar = path.with_name("place_names.json.gz")
        names = {}
        if sidecar.exists():
            with gzip.open(sidecar, "rt", encoding="utf-8") as fh:
                payload = json.load(fh)
            if payload["snapshot"] == sha256(path.read_bytes()).hexdigest():
                names = payload["names"]
        with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
            for index, r in enumerate(csv.DictReader(fh)):
                elevation = r.get("elevation_m") or ""
                args = (
                    r["admin1"],
                    float(r["lat"]),
                    float(r["lon"]),
                    int(r["population"]),
                    int(elevation) if elevation else None,
                )
                place = Place(r["kind"], r["country_code"], r["name"], *args)
                places.append(place)
                if str(index) in names:
                    translated[place] = names[str(index)]
                if r["ascii_name"] != r["name"]:
                    places.append(Place(r["kind"], r["country_code"], r["ascii_name"], *args))
        return cls(places, translated)

    def country_name(self, code: str, lang: str = "en") -> str:
        p = self.countries.get(code)
        if p and lang != "en":
            return _territories(lang).get(code, p.name)
        return p.name if p else code

    def _country_codes(self, lang: str) -> dict[str, str]:
        if lang in self._country_index:
            return self._country_index[lang]
        codes = {}
        for code, place in self.countries.items():
            for name in (place.name, _territories("en").get(code, ""), self.country_name(code, lang)):
                if name:
                    k = key(name)
                    codes[k] = code if codes.get(k, code) == code else ""
        self._country_index[lang] = codes
        return codes

    def country_code(self, name: str, lang: str = "en") -> str | None:
        """Resolve ISO codes or exact country names in the selected locale."""
        if not isinstance(name, str):
            return None
        if name.strip().upper() in self.countries:
            return name.strip().upper()
        return self._country_codes(lang).get(key(name)) or None

    def country_options(self, lang: str = "en") -> list[tuple[str, str]]:
        """Stable ISO values with human-readable labels."""
        return sorted(((c, self.country_name(c, lang)) for c in self.countries), key=lambda x: key(x[1]))

    def display_name(self, place: Place, lang: str) -> str:
        return self._display.get((place, lang), place.name)

    def find(self, country_code: str, place: str) -> Place | None:
        """Best match for a typed place inside a country, or None.

        In order: the exact name (accents and case ignored), each comma-separated
        part, a known alias (parks, sites, short forms), then a close spelling
        ("Bogtoa" -> "Bogota"). The caller shows the matched name to the clinician.
        """
        if not place.strip():
            return None
        hit = self._find_exact(country_code, place)
        if hit:
            return hit
        parts = [place, *[x for x in re.split(r"[,，、،]", place) if x.strip()]]
        for part in parts:
            spec = self.aliases.get((country_code, key(part)))
            if spec and "same_as" in spec:
                hit = self._find_exact(country_code, spec["same_as"])
                if hit:
                    return hit
            elif spec:
                return Place(
                    "site",
                    country_code,
                    part.strip(),
                    "",
                    spec["lat"],
                    spec["lon"],
                    0,
                    spec.get("elevation_m"),
                )
        names = self._names_by_country.get(country_code, [])
        for part in parts:
            k = key(part)
            if len(k) < 4 or any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN ") for c in k):
                continue
            # One slip of the keyboard (a swapped, missing, extra or wrong letter): the
            # most populous such place. Then a looser spelling match.
            near = [n for n in names if abs(len(n) - len(k)) <= 1 and _one_edit(k, n)]
            if near:
                return max((self._by_name[(country_code, n)][0] for n in near), key=lambda p: p.population)
            close = difflib.get_close_matches(k, names, n=1, cutoff=FUZZY_CUTOFF)
            if close:
                return self._by_name[(country_code, close[0])][0]
        return None

    def _find_exact(self, country_code: str, place: str) -> Place | None:
        # "Ubud, Bali" -> try "Ubud" first, then "Bali"
        parts = [part.strip() for part in re.split(r"[,，、،]", place) if part.strip()]
        for part in [place, *parts]:
            name = key(part)
            canonical = self._by_name.get((country_code, name), [])
            alternatives = self._alternatives.get((country_code, name), [])
            others = {key(x) for x in parts if key(x) != name}
            for hit in (*canonical, *alternatives):
                admin = key(hit.admin1)
                region_names = self._admin_keys.get((country_code, hit.admin1), set())
                if others & ({admin, _ADMIN_SUFFIX.sub("", admin)} | region_names):
                    return hit
            if canonical:
                return canonical[0]
            if alternatives:
                return alternatives[0]
        return None

    def locate(self, stop: Stop) -> Stop:
        """Fill in lat/lon on a stop (city/region if found, else country centre)."""
        hit = self.find(stop.country_code, stop.place)
        if hit:
            stop.lat, stop.lon, stop.place_found = hit.lat, hit.lon, True
            stop.elevation_m = hit.elevation_m
            stop.place_matched = hit.name
        elif stop.country_code in self.countries:
            c = self.countries[stop.country_code]
            stop.lat, stop.lon, stop.place_found = c.lat, c.lon, False
        return stop


@lru_cache(maxsize=1)
def default_gazetteer() -> Gazetteer:
    return Gazetteer.from_file()
