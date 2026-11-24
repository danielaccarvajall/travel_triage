"""Draw the header artwork (static/img/world.svg) from Natural Earth borders.

Natural Earth is public domain, so the picture needs no licence. A light
world map with a few flight arcs, meant to sit behind the title on a dark
background. Run once; the SVG is committed.

    python scripts/build_banner_art.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "world_countries.geojson"
OUT = ROOT / "static" / "img" / "world.svg"
W, H = 1600, 640  # equirectangular, latitudes 75N to 56S cropped


def xy(lon: float, lat: float) -> tuple[float, float]:
    return (lon + 180) / 360 * W, (75 - lat) / 131 * H


def ring_path(ring) -> str:
    pts = [xy(lon, lat) for lon, lat in ring]
    return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "Z"


def arc(a, b, lift=0.22) -> str:
    (x1, y1), (x2, y2) = xy(*a), xy(*b)
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2 - abs(x2 - x1) * lift
    return f"M{x1:.1f},{y1:.1f}Q{mx:.1f},{my:.1f} {x2:.1f},{y2:.1f}"


def main() -> None:
    gj = json.loads(SRC.read_text(encoding="utf-8"))
    paths = []
    for f in gj["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            paths.append(ring_path(poly[0]))
    london, lagos, cairo, nairobi, delhi, bangkok, rio, lima = (
        (-0.1, 51.5),
        (3.4, 6.5),
        (31.2, 30.0),
        (36.8, -1.3),
        (77.2, 28.6),
        (100.5, 13.8),
        (-43.2, -22.9),
        (-77.0, -12.0),
    )
    routes = [
        (london, lagos),
        (london, nairobi),
        (london, delhi),
        (london, rio),
        (cairo, bangkok),
        (rio, lima),
    ]
    dots = {london, lagos, cairo, nairobi, delhi, bangkok, rio, lima}
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid slice">',
        '<g fill="#ffffff" fill-opacity=".07" stroke="#ffffff" stroke-opacity=".22" stroke-width=".8">',
        *[f'<path d="{d}"/>' for d in paths],
        "</g>",
        '<g fill="none" stroke="#7fe0d9" stroke-opacity=".75" stroke-width="2" stroke-dasharray="6 6">',
        *[f'<path d="{arc(a, b)}"/>' for a, b in routes],
        "</g>",
        '<g fill="#f6c453">',
        *[f'<circle cx="{xy(*p)[0]:.1f}" cy="{xy(*p)[1]:.1f}" r="5"/>' for p in dots],
        "</g>",
        "</svg>",
    ]
    OUT.write_text("\n".join(svg), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
