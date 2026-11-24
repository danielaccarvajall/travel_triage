"""The map: the patient's route and the outbreak alerts around it.

Visual grammar (also explained in the legend under the map):

* **Route**: numbered blue pins for stays, purple pins for transits, joined
  by a line in travel order (dashed into and out of a transit).
* **Alerts placed at a city or region**: circles. Small solid circle = city,
  large hollow circle = region (approximate centre).
* **Alerts placed only at country level**: the country is shaded, because a
  pin in the middle of the country would suggest a precision we do not have.
* **Colour = confidence of the source**: red = high (official agencies),
  orange = medium (curated secondary), yellow = low (news).

Base map tiles are optional. Tile servers only receive the map area being
viewed, never patient details, but "offline" mode draws country borders from
a local file and makes no outside request at all.
"""

from __future__ import annotations

import html
import json
from datetime import date, timedelta
from functools import lru_cache

import folium

from .alerts import OutbreakAlert
from .patient import Patient, StopKind
from .places import WORLD_FILE
from .reference import Reference
from .rules import Assessment, Level, alert_overlaps_stay, haversine_km

CONFIDENCE_COLOURS = {"high": "#c0392b", "medium": "#e67e22", "low": "#f1c40f"}
STAY_COLOUR, TRANSIT_COLOUR = "#1f5fa8", "#7b3fa0"
_CONF_RANK = {"high": 0, "medium": 1, "low": 2}


@lru_cache(maxsize=1)
def world_geojson() -> dict:
    return json.loads(WORLD_FILE.read_text(encoding="utf-8"))


def alerts_for_map(patient: Patient, alerts: list[OutbreakAlert], ref: Reference,
                   show_all: bool, recent_days: int = 120) -> list[OutbreakAlert]:
    """Alerts worth drawing.

    Default: reports whose period overlaps a stay and that are either in a
    visited country or placed precisely (city/region) within ``map_radius_km``
    of the route. ``show_all``: every report of the last ``recent_days`` days.
    """
    radius = ref.settings["alerts"]["map_radius_km"]
    since = patient.seen_on - timedelta(days=recent_days)
    out = []
    for a in alerts:
        if not a.disease_id or not a.places:
            continue
        if show_all:
            if a.published is None or a.published >= since:
                out.append(a)
            continue
        for s in patient.route:
            if not alert_overlaps_stay(a, s, ref):
                continue
            if any(p.country_code == s.country_code or (
                    p.precision in ("city", "admin1") and p.lat is not None and s.lat is not None
                    and haversine_km(p.lat, p.lon, s.lat, s.lon) <= radius) for p in a.places):
                out.append(a)
                break
    return out


def _popup(a: OutbreakAlert, place_label: str, precision_label: str, t) -> str:
    return (
        f"<b>{html.escape(a.disease_name or '')}</b><br>"
        f"{html.escape(place_label)} <i>({html.escape(precision_label)})</i><br>"
        f"{html.escape(a.source_label)}{' · ' + html.escape(a.severity) if a.severity else ''}<br>"
        f"{t('map.published')}: {a.published or '?'} · {t('map.confidence')}: {t('confidence.' + a.confidence)}<br>"
        f"<a href='{html.escape(a.url)}' target='_blank' rel='noopener'>{html.escape(a.title[:120])}</a>"
    )


def build_map(patient: Patient, assessment: Assessment, alerts: list[OutbreakAlert], ref: Reference,
              t, country_name=lambda c: c, show_all: bool = False, tiles: bool = True) -> folium.Map:
    fmap = folium.Map(location=[20, 10], zoom_start=2, tiles="OpenStreetMap" if tiles else None,
                      control_scale=True, world_copy_jump=True)
    world = world_geojson()
    if not tiles:
        folium.GeoJson(world, name="borders", style_function=lambda f: {
            "fillColor": "#f3f1ec", "color": "#9a9a9a", "weight": 0.6, "fillOpacity": 1},
            control=False).add_to(fmap)

    shown = alerts_for_map(patient, alerts, ref, show_all)
    flagged = {e.alert.alert_id for d in assessment.diseases if d.level != Level.NOT_FLAGGED for e in d.evidence}

    # Country-level reports shade the country. Without "show all", only the
    # visited countries are shaded: a "Global measles" notice lists ~200
    # countries and would otherwise paint the whole map.
    visited = {s.country_code for s in patient.route}
    by_country: dict[str, list[OutbreakAlert]] = {}
    # Precise reports at the same point (e.g. 20 daily ECDC updates on the same
    # province) become one marker listing them all.
    by_point: dict[tuple, list[tuple[OutbreakAlert, object]]] = {}
    for a in shown:
        for p in a.places:
            if p.precision == "country" and p.country_code and (show_all or p.country_code in visited):
                by_country.setdefault(p.country_code, []).append(a)
            elif p.precision in ("city", "admin1") and p.lat is not None:
                by_point.setdefault((round(p.lat, 3), round(p.lon, 3), p.precision), []).append((a, p))

    precise_layer = folium.FeatureGroup(name=t("map.layer_precise"))
    for (lat, lon, precision), items in by_point.items():
        best = min((a for a, _ in items), key=lambda a: _CONF_RANK.get(a.confidence, 3))
        colour = CONFIDENCE_COLOURS.get(best.confidence, "#888")
        is_city = precision == "city"
        used = any(a.alert_id in flagged for a, _ in items)
        place_label = items[0][1].label
        unique = {a.alert_id: (a, p) for a, p in items}.values()
        latest = sorted(unique, key=lambda ap: ap[0].published or date.min, reverse=True)
        body = "<hr style='margin:4px 0'>".join(
            _popup(a, p.label, t("precision." + p.precision), t) for a, p in latest[:5])
        if len(latest) > 5:
            body += f"<br><i>{html.escape(t('evidence.more', n=len(latest) - 5))}</i>"
        diseases = sorted({a.disease_name for a, _ in items if a.disease_name})
        folium.CircleMarker(
            [lat, lon], radius=6 if is_city else 13, color=colour,
            weight=3.5 if used else 1.5, fill=True,
            fill_opacity=0.8 if is_city else 0.2, dash_array=None if is_city else "4 3",
            tooltip=f"{place_label}: {', '.join(diseases)}",
            popup=folium.Popup(body, max_width=340),
        ).add_to(precise_layer)

    country_layer = folium.FeatureGroup(name=t("map.layer_country"))
    polygons = {f["properties"]["iso2"]: f for f in world["features"]}
    for cc, items in by_country.items():
        best = min(items, key=lambda a: _CONF_RANK.get(a.confidence, 3))
        colour = CONFIDENCE_COLOURS.get(best.confidence, "#888")
        diseases = sorted({a.disease_name for a in items if a.disease_name})
        body = "<br>".join(_popup(a, country_name(cc), t("precision.country"), t)
                           for a in sorted(items, key=lambda a: a.published or date.min, reverse=True)[:6])
        tooltip = f"{country_name(cc)}: {', '.join(diseases)}"
        if cc in polygons:
            folium.GeoJson(
                polygons[cc], style_function=lambda f, c=colour: {
                    "fillColor": c, "color": c, "weight": 1, "fillOpacity": 0.25},
                tooltip=tooltip, popup=folium.Popup(body, max_width=340),
            ).add_to(country_layer)
        else:   # small countries missing from the 1:110m borders file
            loc = next((s for s in patient.route if s.country_code == cc and s.lat is not None), None)
            p = next((p for a in items for p in a.places if p.country_code == cc and p.lat is not None), None)
            point = (p.lat, p.lon) if p else ((loc.lat, loc.lon) if loc else None)
            if point:
                folium.Circle(point, radius=60000, color=colour, fill=True, fill_opacity=0.25,
                              tooltip=tooltip, popup=folium.Popup(body, max_width=340)).add_to(country_layer)
    country_layer.add_to(fmap)
    precise_layer.add_to(fmap)

    # --- patient route -------------------------------------------------------------
    route_layer = folium.FeatureGroup(name=t("map.layer_route"))
    points = []
    for i, s in enumerate(patient.route, start=1):
        if s.lat is None:
            continue
        points.append((s, (s.lat, s.lon)))
        colour = TRANSIT_COLOUR if s.kind == StopKind.TRANSIT else STAY_COLOUR
        kind = t("route.transit") if s.kind == StopKind.TRANSIT else t("route.stay")
        dates = f"{s.arrived or '?'} → {s.left or '?'}"
        folium.Marker(
            [s.lat, s.lon],
            tooltip=f"{i}. {html.escape(s.place or country_name(s.country_code))} ({kind}) {dates}",
            icon=folium.DivIcon(html=(
                f"<div style='background:{colour};color:#fff;border:2px solid #fff;border-radius:50%;"
                f"width:26px;height:26px;line-height:22px;text-align:center;font:bold 13px sans-serif;"
                f"box-shadow:0 1px 4px rgba(0,0,0,.5)'>{i}</div>"), icon_size=(26, 26), icon_anchor=(13, 13)),
        ).add_to(route_layer)
    for (a, pa), (b, pb) in zip(points, points[1:]):
        transit = StopKind.TRANSIT in (a.kind, b.kind)
        folium.PolyLine([pa, pb], color=TRANSIT_COLOUR if transit else STAY_COLOUR, weight=2.5,
                        dash_array="6 6" if transit else None, opacity=0.9).add_to(route_layer)
    route_layer.add_to(fmap)
    folium.LayerControl(collapsed=True).add_to(fmap)

    if points:
        lats = [p[1][0] for p in points]
        lons = [p[1][1] for p in points]
        pad = 4 if len(points) > 1 else 8
        fmap.fit_bounds([[min(lats) - pad, min(lons) - pad], [max(lats) + pad, max(lons) + pad]])
    return fmap
