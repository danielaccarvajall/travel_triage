"""The map background: always the detailed Esri tiles, with offline borders underneath.

CARTO's raster tiles started returning an "API KEY REQUIRED" placeholder in
September 2026. A placeholder is still a valid image, so a plain "status 200"
check would not catch it. The network test below therefore fetches tiles of
two very different places and requires them to differ: a watermark is the
same picture everywhere. It is skipped when there is no internet access.
"""

from __future__ import annotations

import urllib.request

import pytest

pytest.importorskip("folium")

from app_helpers import TODAY  # noqa: E402

from travel_triage.i18n import Translator  # noqa: E402
from travel_triage.mapview import (  # noqa: E402
    DARK_LABELS_URL,
    DARK_TILES_URL,
    LABELS_URL,
    TILES_URL,
    build_world_map,
)
from travel_triage.reference import default_reference  # noqa: E402


def test_map_always_has_the_detailed_background_and_an_offline_fallback():
    html = build_world_map([], default_reference(), Translator("en"), today=TODAY).get_root().render()
    assert "World_Light_Gray_Base" in html and "World_Light_Gray_Reference" in html
    assert "Esri" in html  # attribution shown on the map
    assert "France" in html  # local borders kept in the page, with country names, if tiles fail
    # ...but only drawn when a tile fails, so panning and zooming stay fast
    assert "removeLayer" in html and "tileerror" in html
    for url in (TILES_URL, LABELS_URL, DARK_TILES_URL, DARK_LABELS_URL):
        assert "key" not in url.lower() and "token" not in url.lower()


def test_night_overview_uses_the_dark_background():
    html = (
        build_world_map([], default_reference(), Translator("en"), today=TODAY, dark=True).get_root().render()
    )
    assert "World_Dark_Gray_Base" in html and "World_Light_Gray_Base" not in html


def _get(url: str) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "travel-triage-tile-check"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.headers.get("Content-Type", ""), r.read()


@pytest.mark.parametrize("template", [TILES_URL, LABELS_URL, DARK_TILES_URL, DARK_LABELS_URL])
def test_tiles_load_and_are_not_a_placeholder(template):
    # Zoom 3: (x=4, y=2) covers Europe, (x=2, y=3) South America.
    tiles = []
    for x, y in ((4, 2), (2, 3)):
        try:
            ctype, body = _get(template.format(z=3, x=x, y=y))
        except OSError as exc:  # offline, proxy refusal, DNS ...
            pytest.skip(f"tile server not reachable here: {exc}")
        assert ctype.startswith("image/"), ctype
        assert len(body) > 100
        tiles.append(body)
    assert tiles[0] != tiles[1], "both tiles are identical: probably a placeholder or watermark"
