"""Build the two small geography files the clinician app ships with.

Run once (or when you want fresher boundaries / names); the outputs are
committed so the app never needs the network to place a patient's route:

* ``data/places.csv.gz``  countries, first-level regions and towns
  (> 1,000 people) with coordinates and elevation, from GeoNames (CC BY 4.0).
  Elevation is the GeoNames value, or its digital elevation model (SRTM3 /
  GTOPO30) when none is given; it drives the altitude rule (no malaria or
  dengue high in the Andes, for example).
* ``data/world_countries.geojson``  simplified country borders, from
  Natural Earth 1:110m (public domain), used to shade countries on the map.

Why ship them instead of calling a geocoding web service? A web geocoder
would receive the places a patient visited. Keeping the gazetteer local is
what lets us say "patient data never leaves the app".

Usage:  python scripts/build_app_geodata.py [--src DIR]
``--src`` is a folder with countryInfo.txt, admin1CodesASCII.txt,
cities1000.zip and ne_110m_admin_0_countries.geojson; files missing there
are downloaded.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import zipfile
from collections import defaultdict
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
GEONAMES = "https://download.geonames.org/export/dump/"
NATURAL_EARTH = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
    "v5.1.2/geojson/ne_110m_admin_0_countries.geojson"
)


def _get(src: Path, name: str, url: str) -> bytes:
    path = src / name
    if not path.exists():
        path.write_bytes(requests.get(url, timeout=120).content)
    return path.read_bytes()


def _round_coords(geom, ndigits: int = 2):
    if isinstance(geom, list):
        if geom and isinstance(geom[0], (int, float)):
            return [round(geom[0], ndigits), round(geom[1], ndigits)]
        return [_round_coords(g, ndigits) for g in geom]
    return geom


def _elevation(c: list[str]) -> str:
    """Metres above sea level: GeoNames 'elevation', else its DEM value ('' if unknown)."""
    for value in (c[15] if len(c) > 15 else "", c[16] if len(c) > 16 else ""):
        try:
            v = int(float(value))
        except ValueError:
            continue
        if v > -500:  # -9999 = no data (sea)
            return str(v)
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=ROOT / "data" / "geonames")
    args = ap.parse_args()
    args.src.mkdir(parents=True, exist_ok=True)

    # --- Natural Earth borders -------------------------------------------
    ne = json.loads(_get(args.src, "ne_110m_admin_0_countries.geojson", NATURAL_EARTH))
    label_point: dict[str, tuple[float, float]] = {}
    features = []
    for f in ne["features"]:
        p = f["properties"]
        iso = p["ISO_A2_EH"] if p["ISO_A2_EH"] != "-99" else None
        if not iso:
            continue
        label_point[iso] = (p["LABEL_Y"], p["LABEL_X"])
        features.append(
            {
                "type": "Feature",
                "properties": {"iso2": iso, "name": p["NAME"]},
                "geometry": {
                    "type": f["geometry"]["type"],
                    "coordinates": _round_coords(f["geometry"]["coordinates"]),
                },
            }
        )
    out = ROOT / "data" / "world_countries.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))
    print(f"{out}: {len(features)} countries")

    # --- GeoNames places ---------------------------------------------------
    countries: dict[str, str] = {}
    for line in _get(args.src, "countryInfo.txt", GEONAMES + "countryInfo.txt").decode().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cols = line.split("\t")
        countries[cols[0]] = cols[4]

    admin1_names: dict[tuple[str, str], str] = {}
    for line in (
        _get(args.src, "admin1CodesASCII.txt", GEONAMES + "admin1CodesASCII.txt").decode().splitlines()
    ):
        cols = line.split("\t")
        if len(cols) >= 3:
            cc, code = cols[0].split(".", 1)
            admin1_names[(cc, code)] = cols[1]

    raw = zipfile.ZipFile(io.BytesIO(_get(args.src, "cities1000.zip", GEONAMES + "cities1000.zip")))
    reader = csv.reader(
        io.StringIO(raw.read("cities1000.txt").decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    )
    rows = []
    weights: dict[tuple, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for c in reader:
        if len(c) < 15 or c[6] != "P" or c[8] not in countries:
            continue
        lat, lon, pop = float(c[4]), float(c[5]), int(c[14] or 0)
        region = admin1_names.get((c[8], c[10]), "")
        elevation = _elevation(c)
        rows.append(["city", c[8], c[1], c[2], region, round(lat, 4), round(lon, 4), pop, elevation])
        for key in ((c[8],), (c[8], region)):
            w = weights[key]
            w[0] += lat * max(pop, 1)
            w[1] += lon * max(pop, 1)
            w[2] += max(pop, 1)

    for (cc, _code), name in admin1_names.items():
        w = weights.get((cc, name))
        if cc in countries and w:
            rows.append(
                ["admin1", cc, name, name, name, round(w[0] / w[2], 4), round(w[1] / w[2], 4), int(w[2]), ""]
            )
    for cc, name in countries.items():
        if cc in label_point:
            lat, lon = label_point[cc]
        elif (cc,) in weights:
            w = weights[(cc,)]
            lat, lon = w[0] / w[2], w[1] / w[2]
        else:
            continue
        rows.append(["country", cc, name, name, "", round(lat, 4), round(lon, 4), 0, ""])

    out = ROOT / "data" / "places.csv.gz"
    with gzip.open(out, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "kind",
                "country_code",
                "name",
                "ascii_name",
                "admin1",
                "lat",
                "lon",
                "population",
                "elevation_m",
            ]
        )
        w.writerows(rows)
    print(f"{out}: {len(rows)} places")


if __name__ == "__main__":
    main()
