"""Town-by-town risk from world risk maps (built by scripts/build_local_risk.py).

``data/local_risk.csv.gz`` holds, for every town where a map has a value, the
value of each layer there (for example the estimated P. falciparum parasite
rate). ``config/risk_grids.toml`` says which layers count for which disease and
below which value a town counts as having no local transmission.

A stop is matched to the nearest town in the file within ``MAX_KM``. A stop
with no town nearby gets no estimate, and the risk engine falls back to the
altitude rule and the country list, so a missing value never hides a risk.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .reference import PROJECT_ROOT

GRID_FILE = PROJECT_ROOT / "data" / "local_risk.csv.gz"
LAYERS_FILE = PROJECT_ROOT / "data" / "layers" / "layers.json"
CONFIG_FILE = PROJECT_ROOT / "config" / "risk_grids.toml"
MAX_KM = 10.0  # a stop further than this from every town with a value gets no estimate
CELL = 0.25  # degrees; towns are bucketed by cell for a quick nearest-town search


@dataclass(frozen=True)
class GridEstimate:
    """What the maps say about one disease at one place."""

    value: float  # highest value among the disease's layers
    layer: str  # the layer that gave it
    title: str  # e.g. "P. falciparum parasite rate, age 2-10"
    source: str  # e.g. "Malaria Atlas Project 2026"
    unit: str  # "fraction" or "probability"
    no_risk: bool  # below the disease's threshold

    @property
    def shown(self) -> str:
        """The value as a clinician reads it: '12 %' for a rate, '0.45' for a probability."""
        if self.unit == "fraction":
            pct = self.value * 100
            return "<0.1 %" if 0 < pct < 0.1 else f"{pct:.1f} %" if pct < 10 else f"{pct:.0f} %"
        return f"{self.value:.2f}"


class LocalGrid:
    def __init__(self, rows: list[tuple[str, float, float, dict[str, float]]], layers: dict, diseases: dict):
        self.layers = layers  # layer id -> metadata (layers.json)
        self.diseases = {d: cfg for d, cfg in diseases.items() if any(lid in layers for lid in cfg["layers"])}
        self._cells: dict[tuple[int, int], list[tuple[str, float, float, dict[str, float]]]] = {}
        for row in rows:
            self._cells.setdefault(self._cell(row[1], row[2]), []).append(row)

    @staticmethod
    def _cell(lat: float, lon: float) -> tuple[int, int]:
        return int(math.floor(lat / CELL)), int(math.floor(lon / CELL))

    def __bool__(self) -> bool:
        return bool(self._cells)

    def covers(self, disease_id: str) -> bool:
        return disease_id in self.diseases

    def _nearest(self, country: str, lat: float, lon: float):
        ci, cj = self._cell(lat, lon)
        best, best_km = None, MAX_KM
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for row in self._cells.get((ci + di, cj + dj), ()):
                    if row[0] != country:
                        continue
                    km = _km(lat, lon, row[1], row[2])
                    if km <= best_km:
                        best, best_km = row, km
        return best

    def estimate(self, disease_id: str, country: str, lat, lon) -> GridEstimate | None:
        cfg = self.diseases.get(disease_id)
        if cfg is None or lat is None or lon is None:
            return None
        row = self._nearest(country, float(lat), float(lon))
        if row is None:
            return None
        values = [(row[3][lid], lid) for lid in cfg["layers"] if lid in row[3]]
        if not values:
            return None
        value, lid = max(values)
        meta = self.layers[lid]
        year = str(meta.get("version", ""))
        year = next((year[i : i + 4] for i in range(len(year) - 3) if year[i : i + 4].isdigit()), "")
        return GridEstimate(
            value=value,
            layer=lid,
            title=meta["title"],
            source=f"{meta['source']} {year}".strip(),
            unit=meta["unit"],
            no_risk=value < cfg["no_risk_below"],
        )


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def load_grid(
    grid_file: Path = GRID_FILE, layers_file: Path = LAYERS_FILE, config: Path = CONFIG_FILE
) -> LocalGrid:
    """The grid, or an empty one if the files have not been built yet."""
    if not (grid_file.exists() and layers_file.exists() and config.exists()):
        return LocalGrid([], {}, {})
    layers = json.loads(layers_file.read_text(encoding="utf-8"))
    diseases = tomllib.loads(config.read_text(encoding="utf-8")).get("diseases", {})
    rows = []
    with gzip.open(grid_file, "rt", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        names = [n for n in reader.fieldnames or [] if n in layers]
        for r in reader:
            vals = {n: float(r[n]) for n in names if r[n]}
            if vals:
                rows.append((r["country_code"], float(r["lat"]), float(r["lon"]), vals))
    return LocalGrid(rows, layers, diseases)


@lru_cache(maxsize=1)
def default_grid() -> LocalGrid:
    return load_grid()
