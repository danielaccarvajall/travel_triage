"""Local gazetteer: turns "Lagos, NG" into coordinates without any web call.

Reads ``data/places.csv.gz`` (built by scripts/build_app_geodata.py from
GeoNames). A web geocoder would learn where the patient travelled; this file
keeps that on the server running the app.
"""

from __future__ import annotations

import csv
import gzip
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .patient import Stop
from .reference import PROJECT_ROOT

PLACES_FILE = PROJECT_ROOT / "data" / "places.csv.gz"
WORLD_FILE = PROJECT_ROOT / "data" / "world_countries.geojson"


_ADMIN_SUFFIX = re.compile(r" (region|province|state|governorate|department|district|county|prefecture)$")


def key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", text)).strip()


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
    def __init__(self, places: list[Place]):
        self.countries: dict[str, Place] = {}
        self._by_name: dict[tuple[str, str], list[Place]] = {}
        for p in places:
            if p.kind == "country":
                self.countries[p.country_code] = p
            else:
                names = {key(p.name)}
                if p.kind == "admin1":  # "Mecca Region" is also found as "Mecca"
                    names.add(_ADMIN_SUFFIX.sub("", key(p.name)))
                for n in names:
                    self._by_name.setdefault((p.country_code, n), []).append(p)
        for lst in self._by_name.values():
            # cities before regions with the same name, then larger first
            lst.sort(key=lambda p: (p.kind != "city", -p.population))

    @classmethod
    def from_file(cls, path: Path = PLACES_FILE) -> Gazetteer:
        places = []
        with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                elevation = r.get("elevation_m") or ""
                args = (
                    r["admin1"],
                    float(r["lat"]),
                    float(r["lon"]),
                    int(r["population"]),
                    int(elevation) if elevation else None,
                )
                places.append(Place(r["kind"], r["country_code"], r["name"], *args))
                if r["ascii_name"] != r["name"]:
                    places.append(Place(r["kind"], r["country_code"], r["ascii_name"], *args))
        return cls(places)

    def country_name(self, code: str) -> str:
        p = self.countries.get(code)
        return p.name if p else code

    def country_options(self) -> list[tuple[str, str]]:
        """[(code, name)] sorted by name, for a drop-down."""
        return sorted(((c, p.name) for c, p in self.countries.items()), key=lambda x: x[1])

    def find(self, country_code: str, place: str) -> Place | None:
        """Best match for a typed place inside a country, or None."""
        if not place.strip():
            return None
        # "Ubud, Bali" -> try "Ubud" first, then "Bali"
        parts = [part.strip() for part in place.split(",") if part.strip()]
        for part in [place, *parts]:
            hits = self._by_name.get((country_code, key(part)))
            if hits:
                # "Buenaventura, Valle del Cauca": prefer the town in the region typed.
                others = {key(x) for x in parts if key(x) != key(part)}
                for h in hits:
                    if others and key(h.admin1) in others or _ADMIN_SUFFIX.sub("", key(h.admin1)) in others:
                        return h
                return hits[0]
        return None

    def locate(self, stop: Stop) -> Stop:
        """Fill in lat/lon on a stop (city/region if found, else country centre)."""
        hit = self.find(stop.country_code, stop.place)
        if hit:
            stop.lat, stop.lon, stop.place_found = hit.lat, hit.lon, True
            stop.elevation_m = hit.elevation_m
        elif stop.country_code in self.countries:
            c = self.countries[stop.country_code]
            stop.lat, stop.lon, stop.place_found = c.lat, c.lon, False
        return stop


@lru_cache(maxsize=1)
def default_gazetteer() -> Gazetteer:
    return Gazetteer.from_file()
