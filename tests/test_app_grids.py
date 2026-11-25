"""Town-by-town risk from world risk maps (data/local_risk.csv.gz, config/risk_grids.toml)."""

from __future__ import annotations

import csv
import gzip
import json
from dataclasses import replace

import pytest
from app_helpers import patient, stop

from travel_triage.grids import load_grid
from travel_triage.places import default_gazetteer
from travel_triage.reference import default_reference
from travel_triage.rules import Level, assess

LAYERS = {
    "pf": {
        "title": "P. falciparum parasite rate, age 2-10",
        "source": "Malaria Atlas Project",
        "licence": "CC BY 4.0",
        "version": "Malaria__202608_Global_Pf_Parasite_Rate",
        "unit": "fraction",
        "colour": "#b91c1c",
        "downloaded": "2026-11-24",
        "bounds": [[-60, -180], [75, 180]],
    }
}
CONFIG = '[diseases.malaria_pf]\nlayers = ["pf"]\nno_risk_below = 0.001\n'


@pytest.fixture
def grid(tmp_path):
    """A tiny grid: a town in Lagos with 8 % and a town in Abuja with almost none."""
    rows = [("NG", 6.4541, 3.3947, "0.084"), ("NG", 9.0579, 7.4951, "0.0002")]
    with gzip.open(tmp_path / "g.csv.gz", "wt", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["country_code", "lat", "lon", "pf"])
        w.writerows(rows)
    (tmp_path / "layers.json").write_text(json.dumps(LAYERS))
    (tmp_path / "grids.toml").write_text(CONFIG)
    return load_grid(tmp_path / "g.csv.gz", tmp_path / "layers.json", tmp_path / "grids.toml")


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


def test_nearest_town_within_ten_km(grid):
    e = grid.estimate("malaria_pf", "NG", 6.50, 3.40)  # ~5 km from the Lagos point
    assert e and not e.no_risk and e.shown == "8.4 %" and e.source == "Malaria Atlas Project 2026"
    assert grid.estimate("malaria_pf", "NG", 7.5, 4.5) is None  # nothing near: no estimate
    assert grid.estimate("malaria_pf", "BJ", 6.4541, 3.3947) is None  # same point, other country
    assert grid.estimate("dengue", "NG", 6.4541, 3.3947) is None  # disease without a layer
    low = grid.estimate("malaria_pf", "NG", 9.0579, 7.4951)
    assert low.no_risk and low.shown == "<0.1 %"


def test_missing_files_give_an_empty_grid(tmp_path):
    g = load_grid(tmp_path / "none.csv.gz", tmp_path / "none.json", tmp_path / "none.toml")
    assert not g and g.estimate("malaria_pf", "NG", 6.45, 3.39) is None


def _malaria(ref, gaz, country, place):
    s = gaz.locate(stop(country, 20, 8, place=place))
    a = assess(patient([s], symptoms=("fever", "headache"), onset_days_ago=3), [], ref)
    return next(d for d in a.diseases if d.disease.id == "malaria_pf")


def test_engine_uses_the_map_value_at_the_town(grid, gaz):
    ref = replace(default_reference(), grid=grid)
    lagos = _malaria(ref, gaz, "NG", "Lagos")
    assert lagos.level == Level.HIGH
    assert "grid_risk" in [r.code for f in lagos.findings for r in f.reasons]
    abuja = _malaria(ref, gaz, "NG", "Abuja")
    assert abuja.level == Level.NOT_FLAGGED
    assert [r.code for f in abuja.findings for r in f.reasons] == ["grid_no_risk"]


def test_whole_country_stop_ignores_the_map(grid, gaz):
    ref = replace(default_reference(), grid=grid)
    s = gaz.locate(stop("NG", 20, 8))  # no town typed
    a = assess(patient([s], symptoms=("fever", "headache"), onset_days_ago=3), [], ref)
    d = next(d for d in a.diseases if d.disease.id == "malaria_pf")
    assert d.level != Level.NOT_FLAGGED
    assert "link_endemic" in [r.code for f in d.findings for r in f.reasons]


def test_hand_checked_entries_and_altitude_come_first(gaz):
    ref = default_reference()  # the real grid, if built
    codes = [r.code for f in _malaria(ref, gaz, "CO", "Buenaventura").findings for r in f.reasons]
    assert "local_risk" in codes and "grid_risk" not in codes
    codes = [r.code for f in _malaria(ref, gaz, "ET", "Debre Birhan").findings for r in f.reasons]
    assert codes == ["altitude_no_risk"]


def test_built_files_are_consistent():
    """If the workflow has built the files, every layer has its picture and metadata."""
    from travel_triage.grids import GRID_FILE, LAYERS_FILE

    if not GRID_FILE.exists():
        pytest.skip("risk layers not built")
    layers = json.loads(LAYERS_FILE.read_text())
    for lid, meta in layers.items():
        assert (LAYERS_FILE.parent / f"{lid}.png").exists()
        assert {"title", "source", "licence", "unit", "bounds"} <= set(meta)
    with gzip.open(GRID_FILE, "rt") as fh:
        header = next(csv.reader(fh))
    assert header[:3] == ["country_code", "lat", "lon"] and set(header[3:]) <= set(layers)


def test_world_map_draws_the_chosen_risk_layer(tmp_path):
    from PIL import Image

    from travel_triage.i18n import Translator
    from travel_triage.mapview import build_world_map

    png = tmp_path / "pf.png"
    Image.new("RGBA", (8, 4), (185, 28, 28, 200)).save(png)
    m = build_world_map([], default_reference(), Translator("en"), risk_layer=("Malaria", LAYERS["pf"], png))
    html = m.get_root().render()
    assert "imageOverlay" in html and "data:image/png;base64" in html
    assert (
        "imageOverlay" not in build_world_map([], default_reference(), Translator("en")).get_root().render()
    )
