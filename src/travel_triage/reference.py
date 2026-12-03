"""Clinical reference data: the disease table, endemic areas and rule settings.

Everything here is read from ``config/`` so it can be reviewed by a clinician
without reading code:

* ``disease_reference.csv``  incubation periods, symptoms, tests, red flags
* ``endemic_areas.toml``     countries where each disease is always present
* ``risk_rules.toml``        symptom/exposure/vaccine vocabularies and thresholds
* ``amr_reference.toml``     known antimicrobial resistance by disease and country
"""

from __future__ import annotations

import csv
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass(frozen=True)
class Disease:
    id: str
    name: str
    transmission: str
    key_symptoms: str
    incubation_min_days: float
    incubation_typical: str
    incubation_max_days: float
    endemic_regions: str
    seasonality: str
    suggested_tests: str
    red_flag: str
    followup_questions: str
    source_cdc: str
    source_who: str
    verification: str  # "verified" or "partial" (provisional values)
    verification_notes: str

    @property
    def provisional(self) -> bool:
        return self.verification != "verified"

    def followup_list(self) -> list[str]:
        """'Took chemoprophylaxis? Rural stays?' -> ['Took chemoprophylaxis?', 'Rural stays?']"""
        return [q.strip() for q in re.findall(r"[^?]+\?", self.followup_questions) if q.strip()]


@dataclass(frozen=True)
class EndemicArea:
    countries: frozenset[str]
    partial: frozenset[str]
    season: dict[str, tuple[int, ...]] = field(default_factory=dict)  # region name -> months

    def season_months(self, country: str, regions: dict[str, frozenset[str]]) -> tuple[int, ...] | None:
        """High-transmission months for this country, or None if not stated."""
        for region, months in self.season.items():
            if region == "all" or country in regions.get(region, frozenset()):
                return months
            if region == "south_america" and country in regions.get("tropical_south_america", frozenset()):
                return months
        return None


@dataclass(frozen=True)
class Option:
    """An item of a vocabulary (symptom, exposure or vaccine)."""

    id: str
    label: str
    keywords: tuple[str, ...] = ()
    diseases: tuple[str, ...] = ()
    downgrade: bool = False


@dataclass(frozen=True)
class LocalArea:
    """A place inside a country where the endemic risk differs (config/local_areas.toml)."""

    country: str
    name: str
    points: tuple[tuple[float, float, float], ...]  # (lat, lon, radius_km)
    diseases: frozenset[str]
    effect: str  # "none" or "risk"
    reason: str
    source: str

    def contains(self, lat: float, lon: float) -> bool:
        from math import asin, cos, radians, sin, sqrt

        for plat, plon, radius in self.points:
            dlat, dlon = radians(lat - plat), radians(lon - plon)
            h = sin(dlat / 2) ** 2 + cos(radians(plat)) * cos(radians(lat)) * sin(dlon / 2) ** 2
            if 2 * 6371 * asin(sqrt(h)) <= radius:
                return True
        return False


@dataclass
class Reference:
    diseases: dict[str, Disease]
    endemic: dict[str, EndemicArea]
    regions: dict[str, frozenset[str]]
    symptoms: dict[str, Option]
    exposures: dict[str, Option]
    vaccines: dict[str, Option]
    settings: dict
    local_areas: tuple[LocalArea, ...] = ()
    grid: object = None  # travel_triage.grids.LocalGrid: town-by-town values from world risk maps
    amr_notes: tuple = ()  # amr.AmrNote rows of config/amr_reference.toml

    def grid_estimate(self, disease_id: str, country: str, lat, lon, place_found: bool):
        """What the world risk maps say about this disease at this stop (None if nothing).
        Only stops placed at a town or site count: a whole-country stop never matches."""
        if self.grid is None or not place_found:
            return None
        return self.grid.estimate(disease_id, country, lat, lon)

    def altitude_limit(self, disease_id: str) -> int | None:
        """Elevation (m) above which an endemic country does not count for this disease."""
        return self.settings.get("altitude", {}).get(disease_id)

    def local_area(self, disease_id: str, country: str, lat, lon, place_found: bool) -> LocalArea | None:
        """The local area a stop falls in for this disease, if any. Only stops placed at
        a city or region count: a whole-country stop never matches."""
        if not place_found or lat is None or lon is None:
            return None
        for area in self.local_areas:
            if area.country == country and disease_id in area.diseases and area.contains(lat, lon):
                return area
        return None

    # -- derived lookups ---------------------------------------------------
    def compatible_symptoms(self, disease_id: str) -> set[str]:
        """Symptom ids whose keywords appear in the disease's key_symptoms text."""
        text = self.diseases[disease_id].key_symptoms.lower()
        return {s.id for s in self.symptoms.values() if any(k in text for k in s.keywords)}

    def exposures_for(self, disease_id: str) -> set[str]:
        return {e.id for e in self.exposures.values() if disease_id in e.diseases}

    def vaccines_for(self, disease_id: str) -> list[Option]:
        return [v for v in self.vaccines.values() if disease_id in v.diseases]

    @property
    def must_not_miss(self) -> set[str]:
        return set(self.settings["classification"]["must_not_miss"])

    @property
    def isolate(self) -> set[str]:
        """Diseases that need immediate isolation if suspected ([classification] isolate)."""
        return set(self.settings["classification"].get("isolate", []))

    @property
    def call_id_now(self) -> set[str]:
        """Diseases where Infectious Diseases is contacted without delay."""
        return set(self.settings["classification"].get("call_id_now", []))

    @property
    def exposure_required(self) -> set[str]:
        return set(self.settings["classification"].get("exposure_required", []))

    @property
    def route_required(self) -> set[str]:
        """Diseases caught only through a specific exposure ([classification] route_required)."""
        return set(self.settings["classification"].get("route_required", []))

    @property
    def fever_alone_enough(self) -> set[str]:
        return set(self.settings["classification"].get("fever_alone_enough", []))

    @property
    def generic_symptoms(self) -> set[str]:
        return set(self.settings["classification"]["generic_symptoms"])

    def alert_window_days(self, source: str) -> tuple[int, int]:
        a = self.settings["alerts"]
        return a["lead_days"], a["validity_days"].get(source, a["default_validity_days"])

    def in_season(self, disease_id: str, country: str, months: set[int]) -> bool | None:
        area = self.endemic.get(disease_id)
        if not area:
            return None
        season = area.season_months(country, self.regions)
        if season is None:
            return None
        return bool(months & set(season))


def _float(v: str) -> float:
    return float(v) if v not in ("", None) else 0.0


def _expand(items: list[str], regions: dict[str, frozenset[str]]) -> frozenset[str]:
    out: set[str] = set()
    for item in items:
        if item.startswith("@"):
            out |= regions[item[1:]]
        else:
            out.add(item)
    return frozenset(out)


def load_reference(config_dir: Path = CONFIG_DIR) -> Reference:
    with open(config_dir / "disease_reference.csv", newline="", encoding="utf-8") as fh:
        diseases = {
            r["id"]: Disease(
                id=r["id"],
                name=r["disease"],
                transmission=r["transmission"],
                key_symptoms=r["key_symptoms"],
                incubation_min_days=_float(r["incubation_min_days"]),
                incubation_typical=r["incubation_typical_days"],
                incubation_max_days=_float(r["incubation_max_days"]),
                endemic_regions=r["endemic_regions"],
                seasonality=r["seasonality"],
                suggested_tests=r["suggested_tests"],
                red_flag=r["red_flag"],
                followup_questions=r["followup_questions"],
                source_cdc=r["source_cdc"],
                source_who=r["source_who"],
                verification=r["verification"],
                verification_notes=r["verification_notes"],
            )
            for r in csv.DictReader(fh)
        }

    with open(config_dir / "endemic_areas.toml", "rb") as fh:
        endemic_raw = tomllib.load(fh)
    regions = {k: frozenset(v) for k, v in endemic_raw["regions"].items()}
    endemic = {}
    for did, spec in endemic_raw["endemic"].items():
        if did not in diseases:
            raise ValueError(f"endemic_areas.toml: unknown disease id {did!r}")
        endemic[did] = EndemicArea(
            countries=_expand(spec["countries"], regions),
            partial=_expand(spec.get("partial", []), regions),
            season={k: tuple(v) for k, v in spec.get("season", {}).items()},
        )

    with open(config_dir / "risk_rules.toml", "rb") as fh:
        rules = tomllib.load(fh)

    def options(section: str) -> dict[str, Option]:
        return {
            oid: Option(
                oid,
                spec["label"],
                tuple(spec.get("keywords", ())),
                tuple(spec.get("diseases", ())),
                bool(spec.get("downgrade", False)),
            )
            for oid, spec in rules[section].items()
        }

    ref = Reference(
        diseases,
        endemic,
        regions,
        options("symptoms"),
        options("exposures"),
        options("vaccines"),
        {
            k: rules[k]
            for k in ("timing", "alerts", "classification", "altitude", "hcid_screen", "safety")
            if k in rules
        },
        _load_local_areas(config_dir / "local_areas.toml", diseases),
    )
    host_path = config_dir / "host_rules.toml"
    if host_path.is_file():
        with open(host_path, "rb") as fh:
            ref.settings["host"] = tomllib.load(fh)
        for rid, rule in ref.settings["host"]["rules"].items():
            ids = set(rule.get("diseases", [])) | ({rule["disease"]} if "disease" in rule else set())
            if ids - set(diseases):
                raise ValueError(
                    f"host_rules.toml [rules.{rid}]: unknown diseases {sorted(ids - set(diseases))}"
                )
    from .amr import load_notes

    ref.amr_notes = load_notes(config_dir / "amr_reference.toml", set(diseases))
    hcid = set(ref.settings.get("hcid_screen", {}).get("diseases", []))
    for label, ids in (("hcid_screen", hcid), ("safety", set(ref.settings.get("safety", {})))):
        if ids - set(diseases):
            raise ValueError(f"risk_rules.toml [{label}]: unknown diseases {sorted(ids - set(diseases))}")
    for section in ("exposures", "vaccines"):
        for opt in getattr(ref, section).values():
            unknown = set(opt.diseases) - set(diseases)
            if unknown:
                raise ValueError(f"risk_rules.toml [{section}.{opt.id}]: unknown diseases {sorted(unknown)}")
    return ref


def _load_local_areas(path, diseases) -> tuple[LocalArea, ...]:
    if not path.exists():
        return ()
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    groups = raw.get("groups", {})
    out = []
    for spec in raw.get("area", []):
        ids: set[str] = set()
        for d in spec["diseases"]:
            ids |= set(groups[d[1:]]) if d.startswith("@") else {d}
        unknown = ids - set(diseases)
        if unknown:
            raise ValueError(f"local_areas.toml [{spec['name']}]: unknown diseases {sorted(unknown)}")
        if spec["effect"] not in ("none", "risk"):
            raise ValueError(f"local_areas.toml [{spec['name']}]: effect must be 'none' or 'risk'")
        points = spec.get("points") or [[spec["lat"], spec["lon"], spec["radius_km"]]]
        out.append(
            LocalArea(
                spec["country"],
                spec["name"],
                tuple(tuple(float(x) for x in p) for p in points),
                frozenset(ids),
                spec["effect"],
                spec["reason"],
                spec["source"],
            )
        )
    return tuple(out)


@lru_cache(maxsize=1)
def default_reference() -> Reference:
    from .grids import default_grid

    ref = load_reference()
    ref.grid = default_grid()
    return ref


def months_between(start: date | None, end: date | None) -> set[int]:
    """Calendar months touched by a stay (used for seasonality)."""
    if start is None and end is None:
        return set()
    start = start or end
    end = end or start
    months, y, m = set(), start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.add(m)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months
