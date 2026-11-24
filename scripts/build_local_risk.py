"""Download gridded risk maps and read their value at every town in the gazetteer.

Run by .github/workflows/local-risk.yml (GitHub's runners can reach the data
servers). Layers are listed in config/risk_grids.toml. For each layer:

1. download the raster (a world grid of values, about 5 km per pixel);
2. read the value at every town in data/places.csv.gz. The highest valid value
   in the 3 x 3 pixels around the town is used, so a coastal town whose own
   pixel is sea still gets the value of the land next to it;
3. draw the layer as a transparent PNG in Web Mercator, which is the
   projection of the map in the app, so it lines up with the basemap.

Outputs: data/local_risk.csv.gz, data/layers/<layer>.png, data/layers/layers.json.
A layer that fails to download is reported and skipped; the others still run.

    python scripts/build_local_risk.py                 # download everything
    python scripts/build_local_risk.py --from-dir DIR  # use DIR/<layer>.tif instead

Needs rasterio, numpy and Pillow (build time only; the app does not need them).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import sys
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "risk_grids.toml"
PLACES = ROOT / "data" / "places.csv.gz"
OUT_CSV = ROOT / "data" / "local_risk.csv.gz"
LAYER_DIR = ROOT / "data" / "layers"
MAP_WCS = "https://data.malariaatlas.org/geoserver/ows"
DRYAD = "https://datadryad.org"
UA = {"User-Agent": "travel-triage-build/1.0 (public research data download)"}
PNG_WIDTH = 2048  # Web Mercator picture of each layer
LAT_MIN, LAT_MAX = -60.0, 75.0


# ---- download ----------------------------------------------------------------------------


def fetch_map_wcs(match: str, dest: Path) -> str:
    """Newest Malaria Atlas Project coverage whose id matches the regex ``match``. Returns its id."""
    caps = requests.get(
        MAP_WCS,
        params={"service": "WCS", "version": "2.0.1", "request": "GetCapabilities"},
        headers=UA,
        timeout=120,
    )
    caps.raise_for_status()
    ids = sorted(set(re.findall(r"<wcs:CoverageId>([^<]+)</wcs:CoverageId>", caps.text)))
    if not getattr(fetch_map_wcs, "listed", False):  # once per run, to help choose layers
        print("  all coverages: " + ", ".join(ids))
        fetch_map_wcs.listed = True
    found = [c for c in ids if re.search(match, c, re.I)]
    print(f"  {len(ids)} coverages; matching {match}: {found}")
    if not found:
        raise RuntimeError(f"no coverage ending with {match}")
    cov = found[-1]  # ids start with the release date (e.g. Malaria__202406_...), so the last is the newest
    for extra in ({}, {"scaleFactor": "0.5"}):
        r = requests.get(
            MAP_WCS,
            params={
                "service": "WCS",
                "version": "2.0.1",
                "request": "GetCoverage",
                "coverageId": cov,
                "format": "image/geotiff",
                **extra,
            },
            headers=UA,
            timeout=900,
        )
        if r.ok and r.content[:4] in (b"II*\x00", b"MM\x00*"):
            dest.write_bytes(r.content)
            print(f"  downloaded {cov} {extra or ''}: {len(r.content) / 1e6:.0f} MB")
            return cov
        print(f"  GetCoverage {extra or 'full'} failed: HTTP {r.status_code} {r.text[:300]!r}")
    raise RuntimeError(f"could not download {cov}")


def fetch_dryad(doi: str, match: str, dest: Path) -> str:
    """The GeoTIFF whose name contains ``match`` in the newest version of a Dryad dataset."""
    ds = requests.get(
        f"{DRYAD}/api/v2/datasets/{requests.utils.quote('doi:' + doi, safe='')}", headers=UA, timeout=60
    )
    ds.raise_for_status()
    versions = requests.get(
        DRYAD + ds.json()["_links"]["stash:versions"]["href"], headers=UA, timeout=60
    ).json()
    latest = versions["_embedded"]["stash:versions"][-1]
    files = requests.get(DRYAD + latest["_links"]["stash:files"]["href"], headers=UA, timeout=60).json()
    names = [(f["path"], f["_links"]["stash:download"]["href"]) for f in files["_embedded"]["stash:files"]]
    print(f"  files: {[n for n, _ in names]}")
    path, href = next((n, h) for n, h in names if match in n.lower() and n.lower().endswith((".tif", ".zip")))
    r = requests.get(DRYAD + href, headers=UA, timeout=900)
    r.raise_for_status()
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            tif = next(n for n in z.namelist() if n.lower().endswith(".tif"))
            dest.write_bytes(z.read(tif))
    else:
        dest.write_bytes(r.content)
    print(f"  downloaded {path}: {dest.stat().st_size / 1e6:.0f} MB")
    return path


# ---- read values at towns ------------------------------------------------------------------


def read_places() -> list[dict]:
    with gzip.open(PLACES, "rt", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["kind"] == "city"]


def sample(tif: Path, points: list[tuple[float, float]]) -> list[float | None]:
    """Value of the pixel holding each point. If that pixel has no value (often sea,
    for a coastal town), the highest valid value of the 3 x 3 pixels around it."""
    out: list[float | None] = []
    with rasterio.open(tif) as src:
        data = src.read(1, masked=True)
        inv = ~src.transform
        h, w = data.shape
        for lat, lon in points:
            col, row = inv * (lon, lat)
            r, c = int(math.floor(row)), int(math.floor(col))
            r0, r1, c0, c1 = max(r - 1, 0), min(r + 2, h), max(c - 1, 0), min(c + 2, w)
            if r0 >= r1 or c0 >= c1:
                out.append(None)
                continue
            if 0 <= r < h and 0 <= c < w and data[r, c] is not np.ma.masked:
                v = data[r, c]
            else:
                block = data[r0:r1, c0:c1]
                v = block.max() if block.count() else None
            out.append(None if v is None or v is np.ma.masked or not np.isfinite(v) or v < 0 else float(v))
    return out


def describe(values: list[float | None]) -> str:
    ok = np.array([v for v in values if v is not None])
    if not ok.size:
        return "no values"
    q = np.percentile(ok, [0, 50, 90, 99, 100])
    return f"{ok.size} towns with a value; min/median/p90/p99/max = " + " / ".join(f"{x:.4g}" for x in q)


# ---- draw the layer -------------------------------------------------------------------------


def _merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def render(tif: Path, png: Path, colour: str, vmax: float, vmin: float) -> None:
    """A transparent Web Mercator PNG: stronger colour where the value is higher."""
    with rasterio.open(tif) as src:
        # About 0.1 degree per pixel, keeping the highest value of the pixels merged.
        full = src.read(1, masked=True).astype("float32").filled(np.nan)
        b = src.bounds
    scale = max(1, int(full.shape[1] / 3600))
    h, w = full.shape[0] // scale, full.shape[1] // scale
    with np.errstate(all="ignore"):
        data = np.nanmax(full[: h * scale, : w * scale].reshape(h, scale, w, scale), axis=(1, 3))
    data = np.ma.masked_invalid(data)
    y0, y1 = _merc_y(LAT_MAX), _merc_y(LAT_MIN)
    height = int(PNG_WIDTH * (y0 - y1) / (2 * math.pi))
    ys = y0 + (y1 - y0) * (np.arange(height) + 0.5) / height
    lats = np.degrees(2 * np.arctan(np.exp(ys)) - math.pi / 2)
    lons = -180 + 360 * (np.arange(PNG_WIDTH) + 0.5) / PNG_WIDTH
    rows = ((b.top - lats) / (b.top - b.bottom) * h).astype(int)
    cols = ((lons - b.left) / (b.right - b.left) * w).astype(int)
    inside_r = (rows >= 0) & (rows < h)
    inside_c = (cols >= 0) & (cols < w)
    grid = np.zeros((height, PNG_WIDTH), dtype=float)
    valid = np.zeros((height, PNG_WIDTH), dtype=bool)
    rr, cc = np.clip(rows, 0, h - 1), np.clip(cols, 0, w - 1)
    vals = data.filled(np.nan)[np.ix_(rr, cc)]
    ok = np.isfinite(vals) & (vals >= vmin) & inside_r[:, None] & inside_c[None, :]
    grid[ok] = vals[ok]
    valid[ok] = True
    level = np.clip(np.sqrt(grid / vmax), 0, 1)  # square root: low values stay visible
    rgb = tuple(int(colour[i : i + 2], 16) for i in (1, 3, 5))
    img = np.zeros((height, PNG_WIDTH, 4), dtype=np.uint8)
    img[..., 0], img[..., 1], img[..., 2] = rgb
    img[..., 3] = np.where(valid, (40 + 190 * level).astype(np.uint8), 0)
    png.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img, "RGBA").save(png, optimize=True)
    print(f"  drew {png.name}: {PNG_WIDTH}x{height}, {png.stat().st_size / 1e3:.0f} kB")


# ---- main ----------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from-dir", type=Path, help="use <dir>/<layer>.tif instead of downloading")
    ap.add_argument("--work", type=Path, default=ROOT / "data" / "grids", help="where downloads are kept")
    args = ap.parse_args(argv)
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    places = read_places()
    points = [(float(p["lat"]), float(p["lon"])) for p in places]
    print(f"{len(places)} towns")
    args.work.mkdir(parents=True, exist_ok=True)

    columns: dict[str, list[float | None]] = {}
    meta: dict[str, dict] = {}
    failed = []
    for lid, layer in cfg["layers"].items():
        print(f"[{lid}] {layer['title']}")
        tif = (args.from_dir or args.work) / f"{lid}.tif"
        try:
            if args.from_dir:
                version = tif.name
            elif layer["fetch"] == "map_wcs":
                version = fetch_map_wcs(layer["match"], tif)
            elif layer["fetch"] == "manual":
                if not tif.exists():
                    raise FileNotFoundError(f"no download set up: put the GeoTIFF at {tif.relative_to(ROOT)}")
                version = tif.name
            elif layer["fetch"] == "dryad":
                version = fetch_dryad(layer["doi"], layer["match"], tif)
            else:
                raise ValueError(f"unknown fetch {layer['fetch']}")
            values = sample(tif, points)
            print("  " + describe(values))
            # Fractions (parasite rates) are drawn up to 50 %, probabilities up to 1.
            # Values too low to mean local transmission are left transparent.
            vmax, vmin = (0.5, 0.001) if layer["unit"] == "fraction" else (1.0, 0.05)
            vmax = layer.get("max_shown", vmax)
            render(tif, LAYER_DIR / f"{lid}.png", layer["colour"], vmax, vmin)
        except Exception as exc:  # one failed layer must not stop the others
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            failed.append(lid)
            continue
        columns[lid] = values
        meta[lid] = {
            "title": layer["title"],
            "source": layer["source"],
            "url": layer["url"],
            "licence": layer["licence"],
            "version": version,
            "unit": layer["unit"],
            "colour": layer["colour"],
            "downloaded": datetime.now(UTC).strftime("%Y-%m-%d"),
            "bounds": [[LAT_MIN, -180], [LAT_MAX, 180]],
        }

    if not columns:
        print("No layer could be built.")
        return 1
    # Keep the layers already built by an earlier run when this run failed for them.
    old = {}
    if OUT_CSV.exists() and failed:
        with gzip.open(OUT_CSV, "rt", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                old[(r["country_code"], r["lat"], r["lon"])] = r
    old_meta = (
        json.loads((LAYER_DIR / "layers.json").read_text()) if (LAYER_DIR / "layers.json").exists() else {}
    )
    keep = [lid for lid in failed if lid in old_meta]
    for lid in keep:
        meta[lid] = old_meta[lid]
    names = list(cfg["layers"])
    rows = 0
    with gzip.open(OUT_CSV, "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["country_code", "lat", "lon", *[n for n in names if n in meta]])
        for i, p in enumerate(places):
            vals = []
            for n in names:
                if n in columns:
                    v = columns[n][i]
                    vals.append("" if v is None else f"{v:.4g}")
                elif n in meta:
                    vals.append(old.get((p["country_code"], p["lat"], p["lon"]), {}).get(n, ""))
            if any(vals):
                w.writerow([p["country_code"], p["lat"], p["lon"], *vals])
                rows += 1
    (LAYER_DIR / "layers.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"wrote {OUT_CSV.relative_to(ROOT)} ({rows} towns), layers: {sorted(meta)}; failed: {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
