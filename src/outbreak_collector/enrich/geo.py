"""Turn place names in text into countries, regions and cities with coordinates.

Two building blocks:

* **GeoNames** (free, CC BY 4.0) gives the *gazetteer*: the list of every
  country, first-level region (admin1: state, province...) and every city with
  more than 15,000 inhabitants, with coordinates and population.
* **spaCy** named-entity recognition (NER) finds the place names inside a
  sentence ("...cases in Nairobi, Kenya" -> "Nairobi", "Kenya").

How a report is placed (the resolver):

1. **Countries.** First the countries the source states explicitly (the WHO
   title, CDC country list, FCDO country). If the source states none, the
   countries named in the title, and finally countries NER finds in the text.
   When the source *does* state countries, other countries found in the text
   are ignored: they are usually context ("similar to the 2014 outbreak in
   Guinea"), not where the outbreak is.
2. **Sub-national places.** Each place name from NER is looked up as a region
   (admin1) or city, but only *inside* the countries from step 1. This is what
   stops "Santa Catarina" (Brazil) matching a town of the same name in Mexico.
   If a name is both a region and a city, "X province/state/region" in the
   text picks the region; otherwise the city wins (it is more precise).
3. **Fallback.** A country with no sub-national match is kept as a
   country-level location, marked ``precision="country"`` so the map can show
   it differently (shaded country, not a pin).

Coordinates: cities use their own coordinates. Regions and countries use the
population-weighted centre of their cities (GeoNames' admin1 file has no
coordinates). That is good enough to draw a marker; the ``precision`` field
tells the UI it is approximate.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..models import GeoPrecision, Location
from .diseases import normalise

log = logging.getLogger(__name__)

GEONAMES_BASE = "https://download.geonames.org/export/dump/"
GEONAMES_FILES = ["countryInfo.txt", "admin1CodesASCII.txt", "cities15000.zip"]

# Official names in reports that differ from GeoNames' short names.
COUNTRY_ALIASES = {
    "democratic republic of the congo": "CD",
    "drc": "CD",
    "dr congo": "CD",
    "drc congo": "CD",
    "congo-kinshasa": "CD",
    "republic of the congo": "CG",
    "congo-brazzaville": "CG",
    "united states of america": "US",
    "usa": "US",
    "united states": "US",
    "u.s.": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "u.k.": "GB",
    "great britain": "GB",
    "england": "GB",
    "turkiye": "TR",
    "turkey": "TR",
    "cote d'ivoire": "CI",
    "ivory coast": "CI",
    "viet nam": "VN",
    "vietnam": "VN",
    "lao people's democratic republic": "LA",
    "lao pdr": "LA",
    "republic of korea": "KR",
    "korea": "KR",
    "democratic people's republic of korea": "KP",
    "iran (islamic republic of)": "IR",
    "islamic republic of iran": "IR",
    "bolivia (plurinational state of)": "BO",
    "plurinational state of bolivia": "BO",
    "venezuela (bolivarian republic of)": "VE",
    "bolivarian republic of venezuela": "VE",
    "united republic of tanzania": "TZ",
    "syrian arab republic": "SY",
    "russian federation": "RU",
    "republic of moldova": "MD",
    "czech republic": "CZ",
    "cape verde": "CV",
    "swaziland": "SZ",
    "the gambia": "GM",
    "gambia": "GM",
    "burma": "MM",
    "occupied palestinian territory": "PS",
    "kingdom of saudi arabia": "SA",
    "the netherlands": "NL",
    "netherlands (kingdom of the)": "NL",
    "micronesia (federated states of)": "FM",
    "state of qatar": "QA",
    "east timor": "TL",
    "deutschland": "DE",
    "allemagne": "DE",
    "alemania": "DE",
}

# Suffixes that tell us a name is a region, not a city.
_ADMIN_WORDS = r"(?:province|provinces|state|states|region|regions|department|departments|county|counties|governorate|governorates|division|district|districts|prefecture|oblast|municipality)"
_ADMIN_SUFFIX = re.compile(rf"\s+{_ADMIN_WORDS}$", re.I)
_ADMIN_PREFIX = re.compile(rf"^{_ADMIN_WORDS}\s+of\s+", re.I)

# Generic admin1 names that are also ordinary words; only accepted from NER,
# never from the dictionary scan.
_GENERIC_ADMIN1 = {
    "central",
    "centre",
    "center",
    "east",
    "west",
    "north",
    "south",
    "eastern",
    "western",
    "northern",
    "southern",
    "capital",
    "coast",
    "coastal",
    "islands",
    "lakes",
    "river",
    "national",
    "upper",
    "lower",
    "north east",
    "north west",
    "south east",
    "south west",
    "far north",
    "littoral",
    "plateau",
    "plateaux",
    "savanes",
    "lagunes",
    "interior",
    "district of columbia",
}

# Local-language spellings used in reports but missing from GeoNames' ASCII file.
ADMIN1_ALIASES = {
    ("CD", "nord kivu"): "North Kivu",
    ("CD", "sud kivu"): "South Kivu",
    ("CD", "kongo central"): "Bas-Congo",
    ("CD", "haut uele"): "Haut-Uele",
}

# A city that shares its name with a region wins only if it is this large
# ("Nairobi", "Kinshasa"); otherwise the region wins ("Oregon", "Washington").
BIG_CITY_POPULATION = 1_000_000

# NER labels that denote places.
_PLACE_LABELS = {"GPE", "LOC", "FAC"}


def _key(name: str) -> str:
    """Normalised lookup key: no accents, lower case, punctuation as spaces."""
    name = normalise(name)
    name = re.sub(r"[^\w' ]+", " ", name)
    return re.sub(r"\s+", " ", name).strip()


@dataclass
class City:
    geonames_id: int
    name: str
    country: str
    admin1_code: str
    lat: float
    lon: float
    population: int


@dataclass
class Admin1:
    country: str
    code: str
    name: str
    geonames_id: int


class Gazetteer:
    """In-memory index of GeoNames countries, admin1 regions and cities."""

    def __init__(self, countries: dict[str, str], admin1: list[Admin1], cities: list[City]):
        self.country_names = countries  # ISO2 -> display name
        self.country_by_key: dict[str, str] = {}  # key -> ISO2
        for iso, name in countries.items():
            self.country_by_key[_key(name)] = iso
        for alias, iso in COUNTRY_ALIASES.items():
            if iso in countries:
                self.country_by_key[_key(alias)] = iso

        self.admin1_by_country: dict[str, dict[str, Admin1]] = defaultdict(dict)
        self.admin1_by_code: dict[tuple[str, str], Admin1] = {}
        for a in admin1:
            self.admin1_by_code[(a.country, a.code)] = a
            for variant in {a.name, _ADMIN_SUFFIX.sub("", a.name)}:
                self.admin1_by_country[a.country][_key(variant)] = a

        for (cc, alias), target in ADMIN1_ALIASES.items():
            a = self.admin1_by_country.get(cc, {}).get(_key(target))
            if a:
                self.admin1_by_country[cc][alias] = a
        self._admin1_regex: dict[str, re.Pattern | None] = {}

        self.cities_by_country: dict[str, dict[str, list[City]]] = defaultdict(lambda: defaultdict(list))
        weights: dict[tuple, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        for c in cities:
            self.cities_by_country[c.country][_key(c.name)].append(c)
            for key in ((c.country,), (c.country, c.admin1_code)):
                w = weights[key]
                pop = max(c.population, 1)
                w[0] += c.lat * pop
                w[1] += c.lon * pop
                w[2] += pop
        for by_name in self.cities_by_country.values():
            for lst in by_name.values():
                lst.sort(key=lambda c: -c.population)
        self._centroids = {k: (w[0] / w[2], w[1] / w[2]) for k, w in weights.items()}

        # One regex that finds any country name in free text (longest first).
        names = sorted(self.country_by_key, key=len, reverse=True)
        self._country_regex = re.compile(
            r"(?<!\w)(" + "|".join(re.escape(n) for n in names if len(n) > 2) + r")(?!\w)"
        )

    # -- loading ---------------------------------------------------------
    @classmethod
    def load(cls, directory: Path, download: bool = True, http_get=None) -> Gazetteer:
        directory.mkdir(parents=True, exist_ok=True)
        for fname in GEONAMES_FILES:
            path = directory / fname
            if not path.exists():
                if not download:
                    raise FileNotFoundError(path)
                log.info("Downloading GeoNames %s (one-off, then cached)", fname)
                if http_get is None:
                    import requests

                    http_get = lambda url: requests.get(url, timeout=120).content  # noqa: E731
                path.write_bytes(http_get(GEONAMES_BASE + fname))
        return cls.from_files(directory)

    @classmethod
    def from_files(cls, directory: Path) -> Gazetteer:
        countries: dict[str, str] = {}
        with open(directory / "countryInfo.txt", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                cols = line.rstrip("\n").split("\t")
                countries[cols[0]] = cols[4]

        admin1: list[Admin1] = []
        with open(directory / "admin1CodesASCII.txt", encoding="utf-8") as fh:
            for line in fh:
                cols = line.rstrip("\n").split("\t")
                if len(cols) < 4:
                    continue
                cc, code = cols[0].split(".", 1)
                admin1.append(Admin1(cc, code, cols[1], int(cols[3])))

        cities: list[City] = []
        cities_path = directory / "cities15000.zip"
        if cities_path.exists():
            with zipfile.ZipFile(cities_path) as zf:
                raw = zf.read("cities15000.txt").decode("utf-8")
        else:  # tests ship a small plain-text sample
            raw = (directory / "cities15000.txt").read_text(encoding="utf-8")
        reader = csv.reader(io.StringIO(raw), delimiter="\t", quoting=csv.QUOTE_NONE)
        for cols in reader:
            # Only populated places that are actual cities (feature class P).
            if len(cols) < 15 or cols[6] != "P":
                continue
            cities.append(
                City(
                    int(cols[0]),
                    cols[1],
                    cols[8],
                    cols[10],
                    float(cols[4]),
                    float(cols[5]),
                    int(cols[14] or 0),
                )
            )
        return cls(countries, admin1, cities)

    # -- lookups ---------------------------------------------------------
    def country_code(self, name: str) -> str | None:
        key = _key(re.sub(r"\(.*?\)", "", name)) or _key(name)
        return self.country_by_key.get(key) or self.country_by_key.get(_key(name))

    def countries_in(self, text: str) -> list[str]:
        """All countries named anywhere in ``text``, in order of appearance."""
        found: list[str] = []
        for m in self._country_regex.finditer(_key(text)):
            iso = self.country_by_key[m.group(1)]
            if iso not in found:
                found.append(iso)
        return found

    def admin1(self, country: str, name: str) -> Admin1 | None:
        return self.admin1_by_country.get(country, {}).get(_key(name))

    def admin1_mentions(self, country: str, text: str) -> list[Admin1]:
        """Regions of ``country`` written in ``text`` (dictionary scan, no NER).

        spaCy's small model misses many African and Asian region names (it
        tagged "Haut-Uélé" as an organisation), so for countries we already
        know are involved we also scan the text for their region names.
        """
        if country not in self._admin1_regex:
            # Skip regions named like a country ("Panamá" province vs Panama):
            # in text, that name almost always means the country.
            keys = [
                k
                for k in self.admin1_by_country.get(country, {})
                if len(k) >= 4 and k not in _GENERIC_ADMIN1 and k not in self.country_by_key
            ]
            keys.sort(key=len, reverse=True)
            self._admin1_regex[country] = (
                re.compile(r"(?<!\w)(" + "|".join(re.escape(k) for k in keys) + r")(?!\w)") if keys else None
            )
        regex = self._admin1_regex[country]
        if regex is None:
            return []
        found: list[Admin1] = []
        for m in regex.finditer(_key(text)):
            a = self.admin1_by_country[country][m.group(1)]
            if a not in found:
                found.append(a)
        return found

    def city(self, country: str, name: str) -> City | None:
        lst = self.cities_by_country.get(country, {}).get(_key(name))
        return lst[0] if lst else None

    def centroid(
        self, country: str, admin1_code: str | None = None
    ) -> tuple[float, float] | tuple[None, None]:
        key = (country, admin1_code) if admin1_code else (country,)
        return self._centroids.get(key, (None, None))


class GeoResolver:
    def __init__(self, gazetteer: Gazetteer, nlp=None, is_disease_name=None, max_chars: int = 6000):
        self.gaz = gazetteer
        self.nlp = nlp
        self.is_disease_name = is_disease_name or (lambda s: False)
        self.max_chars = max_chars

    @classmethod
    def with_spacy(cls, gazetteer: Gazetteer, model: str, **kw) -> GeoResolver:
        import spacy

        # We only need the entity recogniser; disabling the rest makes it ~3x faster.
        nlp = spacy.load(model, disable=["lemmatizer", "attribute_ruler", "tagger", "parser"])
        return cls(gazetteer, nlp=nlp, **kw)

    def place_names(self, text: str) -> list[tuple[str, bool]]:
        """Place names found by NER, with a flag "the text calls it a region".

        "Ituri and Nord-Kivu Provinces" is a single entity for spaCy, so we
        also split on "and" / commas.
        """
        if not self.nlp or not text:
            return []
        doc = self.nlp(text[: self.max_chars])
        out: list[tuple[str, bool]] = []
        for ent in doc.ents:
            if ent.label_ not in _PLACE_LABELS:
                continue
            span = ent.text
            # Look one word ahead: spaCy often leaves "province" outside the entity.
            following = doc[ent.end].text if ent.end < len(doc) else ""
            is_region = bool(re.fullmatch(_ADMIN_WORDS, following, re.I)) or bool(_ADMIN_SUFFIX.search(span))
            span = _ADMIN_PREFIX.sub("", _ADMIN_SUFFIX.sub("", span))
            span = re.sub(r"^the\s+", "", span, flags=re.I)
            for part in re.split(r"\s*,\s*|\s+and\s+", span):
                part = part.strip(" .'’")
                if len(part) >= 3 and not self.is_disease_name(part):
                    out.append((part, is_region))
        return out

    def resolve(self, title: str, text: str, country_hints: list[str] | None = None) -> list[Location]:
        gaz = self.gaz
        # Step 1: countries
        countries: list[str] = []
        method: dict[str, str] = {}
        for hint in country_hints or []:
            codes = [c for c in [gaz.country_code(hint)] if c] or gaz.countries_in(hint)
            for c in codes:
                if c not in countries:
                    countries.append(c)
                    method[c] = "source_field"
        if not countries:
            for c in gaz.countries_in(title):
                countries.append(c)
                method[c] = "title"
        names = self.place_names(f"{title}. {text}")
        if not countries:
            for name, _ in names:
                c = gaz.country_code(name)
                if c and c not in countries:
                    countries.append(c)
                    method[c] = "ner"

        # Step 2: sub-national places, only inside those countries
        sub: dict[tuple, Location] = {}

        def add_region(c: str, region: Admin1, how: str) -> None:
            lat, lon = gaz.centroid(c, region.code)
            sub.setdefault(
                (c, region.name, None),
                Location(
                    c,
                    gaz.country_names[c],
                    region.name,
                    None,
                    lat,
                    lon,
                    GeoPrecision.ADMIN1,
                    how,
                    region.geonames_id,
                ),
            )

        for name, says_region in names:
            if gaz.country_code(name):
                continue
            # A name can exist in several of the countries (multi-country
            # reports: "Santa Cruz" is a Bolivian department and a small
            # Brazilian town). Score every candidate and keep the best:
            # big city (>= 1M) > region > other city, then larger population.
            candidates: list[tuple[tuple, Location]] = []
            for c in countries:
                region = gaz.admin1(c, name)
                city = gaz.city(c, name)
                if (
                    city
                    and (city.population >= BIG_CITY_POPULATION or not region)
                    and not (says_region and region)
                ):
                    adm = gaz.admin1_by_code.get((c, city.admin1_code))
                    rank = 0 if city.population >= BIG_CITY_POPULATION else 2
                    candidates.append(
                        (
                            (rank, -city.population),
                            Location(
                                c,
                                gaz.country_names[c],
                                adm.name if adm else None,
                                city.name,
                                city.lat,
                                city.lon,
                                GeoPrecision.CITY,
                                "ner",
                                city.geonames_id,
                            ),
                        )
                    )
                elif region:
                    lat, lon = gaz.centroid(c, region.code)
                    candidates.append(
                        (
                            (1, 0),
                            Location(
                                c,
                                gaz.country_names[c],
                                region.name,
                                None,
                                lat,
                                lon,
                                GeoPrecision.ADMIN1,
                                "ner",
                                region.geonames_id,
                            ),
                        )
                    )
            if candidates:
                best = min(candidates, key=lambda t: t[0])[1]
                sub.setdefault((best.country_code, best.admin1, best.city), best)

        full_text = f"{title}. {text}"
        for c in countries:
            for region in gaz.admin1_mentions(c, full_text):
                add_region(c, region, "gazetteer")

        # A region that already contains one of our cities adds nothing.
        city_regions = {
            (loc.country_code, loc.admin1) for loc in sub.values() if loc.precision is GeoPrecision.CITY
        }
        sub = {
            k: loc
            for k, loc in sub.items()
            if not (loc.precision is GeoPrecision.ADMIN1 and (loc.country_code, loc.admin1) in city_regions)
        }

        # Step 3: country-level fallback for countries without a finer match
        locations = list(sub.values())
        covered = {loc.country_code for loc in locations}
        for c in countries:
            if c not in covered:
                lat, lon = gaz.centroid(c)
                locations.append(
                    Location(c, gaz.country_names[c], None, None, lat, lon, GeoPrecision.COUNTRY, method[c])
                )
        return locations
