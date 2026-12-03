"""The map: the patient's route and the outbreak alerts around it.

Visual grammar (also explained in the legend under the map):

* **Route**: numbered blue pins for stays, purple pins for transits, joined
  by a line in travel order (dashed into and out of a transit).
* **Reports placed at a city**: small solid dot (the city was found in the
  report's text, so it can occasionally be wrong).
* **Reports placed at a region**: a large dashed ring around the region's
  approximate centre. It marks an *area*, never the exact place of cases.
* **Reports placed only at country level**: the country is shaded, because a
  pin in the middle of the country would suggest a precision we do not have.
* **Colour = who published it** (source authority), not how likely the
  patient is to be infected: red = official public-health agency,
  orange = secondary source, yellow = news.
* Travel advice (FCDO) is not drawn: it is context, not a report of cases.

The map always has a detailed background: Esri World Light Gray Canvas (Dark
Gray on the night-time overview), labelled in English, with no API key. Tile
servers only receive the map area being viewed, never patient details. Under
the tiles, country borders from a local file (Natural Earth) are drawn as a
fallback: if the tiles cannot load (offline, blocked network) the map still
shows the countries, with each country's localized name on hover.
"""

from __future__ import annotations

import html
import itertools
import json
from dataclasses import replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import folium
from branca.element import MacroElement
from folium.plugins import StripePattern
from jinja2 import Template

from .alerts import OutbreakAlert
from .i18n import cap
from .patient import Patient, StopKind
from .places import WORLD_FILE
from .reference import Reference
from .rules import AUTHORITY_RANK, Assessment, Level, alert_overlaps_stay, haversine_km
from .sciname import italic_html

AUTHORITY_COLOURS = {
    "official_agency": "#c0392b",
    "government_advisory": "#8e44ad",
    "secondary": "#e67e22",
    "news": "#d4ac0d",
}
STAY_COLOUR, TRANSIT_COLOUR = "#1f5fa8", "#7b3fa0"
AMR_COLOUR = "#6D3FB5"  # resistance (amr.py): ring on a stop, hatching on the world maps
AMR_COLOUR_DARK = "#B79AF0"  # the same on the night-time overview map
# Background: Esri "World Light Gray Canvas", a base layer plus a
# separate reference layer with English labels. It needs no API key. (CARTO's
# raster tiles have required a key since September 2026, and the standard
# OpenStreetMap tiles show local scripts such as Arabic or Chinese.)
ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{}/MapServer/tile/{{z}}/{{y}}/{{x}}"
# Night-time style of the overview map: dark sea, controls that match it.
DARK_CSS = (
    "<style>.leaflet-container{background:#0A1C2E}"
    ".leaflet-control-zoom a,.leaflet-control-layers{background:#13304A;color:#E6EEF6;border-color:#2D5577}"
    ".leaflet-control-scale-line{background:rgba(10,28,46,.7);color:#C9D7E4;border-color:#5D7A96}"
    ".leaflet-control-attribution{background:rgba(10,28,46,.7)!important;color:#9FB3C8}"
    ".leaflet-control-attribution a{color:#7FD6CB}</style>"
)
TILES_URL = ESRI.format("World_Light_Gray_Base")
LABELS_URL = ESRI.format("World_Light_Gray_Reference")
DARK_TILES_URL = ESRI.format("World_Dark_Gray_Base")
DARK_LABELS_URL = ESRI.format("World_Dark_Gray_Reference")
TILES_ATTR = (
    "Tiles &copy; <a href='https://www.esri.com'>Esri</a>: Esri, HERE, Garmin, "
    "&copy; <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a> contributors, "
    "and the GIS User Community"
)
TILES_MAX_ZOOM = 16
REGION_RADIUS_M = 90_000  # ring drawn around a region's centre: an area, not a point


@lru_cache(maxsize=1)
class _BordersFallback(MacroElement):
    """Leaflet script: remove the offline borders layer, and add it back on the first tile error."""

    _template = Template(
        """
        {% macro script(this, kwargs) %}
        (function () {
            var map = {{ this._parent.get_name() }};
            var borders = {{ this.borders.get_name() }};
            var shown = false;
            map.removeLayer(borders);
            {{ this.tiles.get_name() }}.on("tileerror", function () {
                if (!shown) { shown = true; borders.addTo(map); borders.bringToBack(); }
            });
        })();
        {% endmacro %}
        """
    )

    def __init__(self, tiles, borders):
        super().__init__()
        self._name = "BordersFallback"
        self.tiles = tiles
        self.borders = borders


def world_geojson() -> dict:
    return json.loads(WORLD_FILE.read_text(encoding="utf-8"))


def alerts_for_map(
    patient: Patient, alerts: list[OutbreakAlert], ref: Reference, show_all: bool, recent_days: int = 120
) -> list[OutbreakAlert]:
    """Alerts worth drawing.

    Default: reports whose period overlaps a stay and that are either in a
    visited country or placed precisely (city/region) within ``map_radius_km``
    of the route. ``show_all``: every report of the last ``recent_days`` days.
    """
    radius = ref.settings["alerts"]["map_radius_km"]
    since = patient.seen_on - timedelta(days=recent_days)
    out = []
    for a in alerts:
        if not a.disease_id or not a.places or a.is_advice:
            continue
        if show_all:
            if a.published is None or a.published >= since:
                out.append(a)
            continue
        for s in patient.route:
            if not alert_overlaps_stay(a, s, ref):
                continue
            if any(
                p.country_code == s.country_code
                or (
                    p.precision in ("city", "admin1")
                    and p.lat is not None
                    and s.lat is not None
                    and haversine_km(p.lat, p.lon, s.lat, s.lon) <= radius
                )
                for p in a.places
            ):
                out.append(a)
                break
    return out


def _popup(a: OutbreakAlert, place, t, country_name) -> str:
    level = ""
    if a.severity:
        level = f"<br>{html.escape(t('evidence.level'))}: {html.escape(a.severity)}"
        if a.level_scale:
            level += f" <i>({html.escape(a.level_scale)})</i>"
    return (
        f"<div dir='{t.direction}'>"
        f"<b>{italic_html(html.escape(t.disease(a.disease_id, a.disease_name or '')))}</b><br>"
        f"{html.escape(place.display_label(country_name))} · <i>{html.escape(cap(t('basis.' + place.basis)))}</i><br>"
        f"{html.escape(a.source_label)} · {html.escape(cap(t('authority.' + a.source_authority)))}{level}<br>"
        f"{t('map.published')}: {a.published or '?'} · {t('evidence.status')}: {html.escape(cap(t('status.' + a.status)))}<br>"
        f"<a href='{html.escape(a.url)}' target='_blank' rel='noopener'>{html.escape(a.title[:120])}</a></div>"
    )


def build_map(
    patient: Patient,
    assessment: Assessment,
    alerts: list[OutbreakAlert],
    ref: Reference,
    t,
    country_name=lambda c: c,
    show_all: bool = False,
    tiles: bool = True,
    recent_days: int = 120,
    risk_layer: tuple[str, dict, Path] | None = None,
    dark: bool = False,
    amr_layer: bool = False,
) -> folium.Map:
    """``risk_layer``: (name, metadata, png) of a world risk map to draw under the reports.

    ``amr_layer``: outline the countries with known antimicrobial resistance (amr.py reference
    table), with the notes, source and year in a popup. Yearly reference data, never real time.

    ``dark``: the same map drawn in the night-time style of the overview page. Only
    colours change: the same reports, places and symbols are drawn.
    """
    fmap = folium.Map(location=[20, 10], zoom_start=2, tiles=None, control_scale=True, world_copy_jump=True)
    if dark:
        fmap.get_root().header.add_child(folium.Element(DARK_CSS))
    base_tiles = None
    if tiles:
        base_tiles = folium.TileLayer(
            DARK_TILES_URL if dark else TILES_URL,
            attr=TILES_ATTR,
            name="Esri Gray",
            max_zoom=TILES_MAX_ZOOM,
            control=False,
        ).add_to(fmap)
        folium.TileLayer(
            DARK_LABELS_URL if dark else LABELS_URL,
            attr=TILES_ATTR,
            name="Esri labels",
            max_zoom=TILES_MAX_ZOOM,
            overlay=True,
            control=False,
        ).add_to(fmap)
    # Draw order: offline borders < risk layer < reports and route.
    folium.map.CustomPane("tt-base", z_index=250, pointer_events=True).add_to(fmap)
    folium.map.CustomPane("tt-risk", z_index=300, pointer_events=False).add_to(fmap)
    canonical_world = world_geojson()
    world = {
        **canonical_world,
        "features": [
            {
                **f,
                "properties": {
                    **f["properties"],
                    "name": localized
                    if (localized := country_name(f["properties"]["iso2"])) != f["properties"]["iso2"]
                    else f["properties"]["name"],
                },
            }
            for f in canonical_world["features"]
        ],
    }
    borders = folium.GeoJson(
        world,
        name="borders",
        style_function=lambda f: (
            {"fillColor": "#16324C", "color": "#2D5577", "weight": 0.6, "fillOpacity": 1}
            if dark
            else {"fillColor": "#f3f1ec", "color": "#9a9a9a", "weight": 0.6, "fillOpacity": 1}
        ),
        tooltip=folium.GeoJsonTooltip(fields=["name"], labels=False, sticky=True),
        control=False,
        pane="tt-base",
    ).add_to(fmap)
    if base_tiles is not None:
        # With the tiles on, the 250 country shapes are taken off the map at once (drawing
        # them under the tiles made every pan, zoom and mouse move slower) and put back only
        # if the tiles cannot load: offline, or a network that blocks the tile server.
        _BordersFallback(base_tiles, borders).add_to(fmap)

    if risk_layer is not None:
        name, meta, png = risk_layer
        folium.raster_layers.ImageOverlay(
            str(png),
            bounds=meta["bounds"],
            name=name,
            opacity=0.85,
            interactive=False,
            pane="tt-risk",
            attr=f"{meta['source']} ({meta['licence']})",
        ).add_to(fmap)

    shown = alerts_for_map(patient, alerts, ref, show_all, recent_days)
    flagged = {
        e.alert.alert_id for d in assessment.diseases if d.level != Level.NOT_FLAGGED for e in d.evidence
    }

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
        best = min((a for a, _ in items), key=lambda a: AUTHORITY_RANK.get(a.source_authority, 9))
        colour = AUTHORITY_COLOURS.get(best.source_authority, "#888")
        is_city = precision == "city"
        used = any(a.alert_id in flagged for a, _ in items)
        place_label = items[0][1].display_label(country_name)
        unique = {a.alert_id: (a, p) for a, p in items}.values()
        latest = sorted(unique, key=lambda ap: ap[0].published or date.min, reverse=True)
        body = "<hr style='margin:4px 0'>".join(_popup(a, p, t, country_name) for a, p in latest[:5])
        if len(latest) > 5:
            body += f"<br><i>{html.escape(t('evidence.more', n=len(latest) - 5))}</i>"
        diseases = sorted({t.disease(a.disease_id, a.disease_name) for a, _ in items if a.disease_name})
        tooltip = f"{place_label} ({t('basis.' + items[0][1].basis)}): {', '.join(diseases)}"
        popup = folium.Popup(body, max_width=340)
        if is_city:
            if dark:  # a soft halo so the points glow on the dark background
                folium.CircleMarker(
                    [lat, lon],
                    radius=16,
                    stroke=False,
                    fill=True,
                    fill_color=colour,
                    fill_opacity=0.22,
                    interactive=False,
                ).add_to(precise_layer)
            folium.CircleMarker(
                [lat, lon],
                radius=8,
                color="#0B1F33" if dark else "#ffffff",
                weight=3.5 if used else 2,
                fill=True,
                fill_color=colour,
                fill_opacity=0.95,
                tooltip=tooltip,
                popup=popup,
            ).add_to(precise_layer)
        else:  # a region: draw an area around its approximate centre, no centre dot
            folium.Circle(
                [lat, lon],
                radius=REGION_RADIUS_M,
                color=colour,
                weight=3 if used else 1.5,
                fill=True,
                fill_opacity=0.12,
                dash_array="6 4",
                tooltip=tooltip,
                popup=popup,
            ).add_to(precise_layer)

    amr_countries = amr_by_country(ref.amr_notes) if amr_layer else {}
    country_layer = folium.FeatureGroup(name=t("map.layer_country"))
    polygons = {f["properties"]["iso2"]: f for f in world["features"]}
    for cc, items in by_country.items():
        best = min(items, key=lambda a: AUTHORITY_RANK.get(a.source_authority, 9))
        colour = AUTHORITY_COLOURS.get(best.source_authority, "#888")
        diseases = sorted({t.disease(a.disease_id, a.disease_name) for a in items if a.disease_name})

        def country_place(a, cc=cc):
            return next(p for p in a.places if p.country_code == cc and p.precision == "country")

        uniq = list({a.alert_id: a for a in items}.values())
        body = "<hr style='margin:4px 0'>".join(
            _popup(a, country_place(a), t, country_name)
            for a in sorted(uniq, key=lambda a: a.published or date.min, reverse=True)[:6]
        )
        tooltip = f"{country_name(cc)}: {', '.join(diseases)}"
        if cc in amr_countries:
            # The report shading sits on top of the resistance hatching here, so its popup
            # carries the resistance notes too: one click shows both.
            body += "<hr style='margin:6px 0'>" + amr_popup_html(cc, amr_countries[cc], ref, t, country_name)
            tooltip += f" · {t('amr.title')}"
        if cc in polygons:
            folium.GeoJson(
                polygons[cc],
                style_function=lambda f, c=colour: {
                    "fillColor": c,
                    "color": c,
                    "weight": 0.8,
                    "dashArray": "4 3",
                    "fillOpacity": 0.12 if show_all else 0.22,
                },
                tooltip=tooltip,
                popup=folium.Popup(body, max_width=340),
            ).add_to(country_layer)
        else:  # small countries missing from the 1:110m borders file
            loc = next((s for s in patient.route if s.country_code == cc and s.lat is not None), None)
            p = next((p for a in items for p in a.places if p.country_code == cc and p.lat is not None), None)
            point = (p.lat, p.lon) if p else ((loc.lat, loc.lon) if loc else None)
            if point:
                folium.Circle(
                    point,
                    radius=60000,
                    color=colour,
                    fill=True,
                    fill_opacity=0.25,
                    tooltip=tooltip,
                    popup=folium.Popup(body, max_width=340),
                ).add_to(country_layer)
    country_layer.add_to(fmap)
    precise_layer.add_to(fmap)

    # --- patient route -------------------------------------------------------------
    route_layer = folium.FeatureGroup(name=t("map.layer_route"))
    # Resistance notes (amr.py) of the flagged diseases, by stop: a violet ring on the stop
    # and the notes in its popup, so known resistance is seen where the patient was.
    amr_by_stop: dict[int, list[str]] = {}
    for d in assessment.diseases:
        if d.level == Level.NOT_FLAGGED:
            continue
        name = t.disease(d.disease.id, d.disease.name)
        for r in getattr(d, "resistance", []):
            for idx in r.stop_indices:
                amr_by_stop.setdefault(idx, []).append(
                    f"<b>{html.escape(name)}</b> · {html.escape(t('amr.kind.' + r.note.kind))}: "
                    f"{html.escape(t.amr_field(r.note, 'finding'))} "
                    f"<i>({html.escape(r.note.source)}, {r.note.year})</i>"
                )
    points = []
    for i, s in enumerate(patient.route, start=1):
        if s.lat is None:
            continue
        points.append((s, (s.lat, s.lon)))
        colour = TRANSIT_COLOUR if s.kind == StopKind.TRANSIT else STAY_COLOUR
        kind = t("route.transit") if s.kind == StopKind.TRANSIT else t("route.stay")
        dates = f"{s.arrived or '?'} → {s.left or '?'}"
        label = html.escape(s.place or country_name(s.country_code))
        notes = amr_by_stop.get(i - 1, [])
        ring = f"0 0 0 4px {AMR_COLOUR}," if notes else ""
        popup = (
            folium.Popup(
                f"<b>{i}. {label}</b><br><b style='color:{AMR_COLOUR}'>{html.escape(t('amr.title'))}</b><br>"
                + "<br>".join(notes)
                + f"<br><span style='color:#4B5B70'>{html.escape(t('amr.map_note'))}</span>",
                max_width=360,
            )
            if notes
            else None
        )
        folium.Marker(
            [s.lat, s.lon],
            tooltip=f"{i}. {label} ({kind}) {dates}" + (f" · {html.escape(t('amr.title'))}" if notes else ""),
            popup=popup,
            icon=folium.DivIcon(
                html=(
                    f"<div style='background:{colour};color:#fff;border:2px solid #fff;border-radius:50%;"
                    f"width:26px;height:26px;line-height:22px;text-align:center;font:bold 13px sans-serif;"
                    f"box-shadow:{ring}0 1px 4px rgba(0,0,0,.5)'>{i}</div>"
                ),
                icon_size=(26, 26),
                icon_anchor=(13, 13),
            ),
        ).add_to(route_layer)
    for (a, pa), (b, pb) in itertools.pairwise(points):
        transit = StopKind.TRANSIT in (a.kind, b.kind)
        folium.PolyLine(
            [pa, pb],
            color=TRANSIT_COLOUR if transit else STAY_COLOUR,
            weight=2.5,
            dash_array="6 6" if transit else None,
            opacity=0.9,
        ).add_to(route_layer)
    route_layer.add_to(fmap)
    if amr_layer:
        add_amr_layer(fmap, canonical_world, ref, t, country_name, dark)
    folium.LayerControl(collapsed=True).add_to(fmap)

    if points:
        lats = [p[1][0] for p in points]
        lons = [p[1][1] for p in points]
        pad = 4 if len(points) > 1 else 8
        fmap.fit_bounds([[min(lats) - pad, min(lons) - pad], [max(lats) + pad, max(lons) + pad]])
    return fmap


# --------------------------------------------------------------------------
# world view: every report, no patient
# --------------------------------------------------------------------------


def filter_alerts(
    alerts: list[OutbreakAlert],
    *,
    diseases=None,
    authorities=None,
    statuses=None,
    since: date | None = None,
    countries: set[str] | None = None,
    regions: set[tuple[str, str]] | None = None,
    sources: set[str] | None = None,
    until: date | None = None,
) -> list[OutbreakAlert]:
    """Filter reports and keep only locations that match all selected geography filters."""
    out = []
    for a in alerts:
        if a.is_advice or not a.disease_id or not a.places:
            continue
        if diseases and a.disease_id not in diseases:
            continue
        if authorities and a.source_authority not in authorities:
            continue
        if statuses and a.status not in statuses:
            continue
        if since and (a.published is None or a.published < since):
            continue
        if until and (a.published is None or a.published > until):
            continue
        if sources and a.source not in sources:
            continue
        if countries or regions:
            places = [
                p
                for p in a.places
                if (not countries or p.country_code in countries) and (not regions or p.region_key in regions)
            ]
            if not places:
                continue
            a = replace(a, places=places)
        out.append(a)
    return out


def amr_by_country(notes) -> dict[str, list]:
    """Reference notes (amr.AmrNote) by ISO country code. Notes for "any country" (intrinsic
    resistance of the organism) are not geographic, so they are not drawn."""
    out: dict[str, list] = {}
    for n in notes:
        for cc in sorted(n.countries - {"*"}):
            out.setdefault(cc, []).append(n)
    return out


def amr_popup_html(cc: str, notes, ref: Reference, t, country_name) -> str:
    """The resistance notes of one country, for a popup: disease, kind, status, finding, source and year."""
    items = "".join(
        f"<li style='margin:.25rem 0'><b>{html.escape(t.disease(n.disease, ref.diseases[n.disease].name))}</b>"
        f" · {html.escape(t('amr.kind.' + n.kind))} · {html.escape(t('amr.status.' + n.status))}<br>"
        f"{html.escape(t.amr_field(n, 'finding'))} <i>({html.escape(n.source)}, {n.year})</i></li>"
        for n in notes
    )
    return (
        f"<b style='color:{AMR_COLOUR}'>{html.escape(t('amr.title'))}</b> · "
        f"<b>{html.escape(country_name(cc))}</b><ul style='padding-left:1rem;margin:.3rem 0'>{items}</ul>"
        f"<span style='color:#4B5B70'>{html.escape(t('amr.map_note'))}</span>"
    )


def add_amr_layer(fmap, world: dict, ref: Reference, t, country_name, dark: bool) -> None:
    """Thin violet hatching on each country with a resistance note, under everything else.

    Outbreak reports use flat colour (country fill, dots), so hatching reads as a different
    kind of information and both stay visible where they overlap: the reports are drawn on
    top, and a country with both lists its resistance notes in the report popup as well.
    """
    by_country = amr_by_country(ref.amr_notes)
    if not by_country:
        return
    colour = AMR_COLOUR_DARK if dark else AMR_COLOUR
    stripes = StripePattern(
        angle=-45, weight=1.4, space_weight=5, color=colour, opacity=0.75 if dark else 0.55, space_opacity=0
    )
    stripes.add_to(fmap)
    folium.map.CustomPane("tt-amr", z_index=320, pointer_events=True).add_to(fmap)
    layer = folium.FeatureGroup(name=t("amr.layer"))
    for f in world["features"]:
        cc = f["properties"].get("iso2")
        notes = by_country.get(cc)
        if not notes:
            continue
        folium.GeoJson(
            f,
            pane="tt-amr",
            style_function=lambda _f, p=stripes: {
                "fillPattern": p,
                "fillOpacity": 1,
                "color": colour,
                "weight": 0.7,
                "opacity": 0.6,
            },
            highlight_function=lambda _f: {"weight": 1.6, "opacity": 1},
            tooltip=f"{html.escape(country_name(cc))} · {html.escape(t('amr.title'))}",
            popup=folium.Popup(amr_popup_html(cc, notes, ref, t, country_name), max_width=380),
        ).add_to(layer)
    layer.add_to(fmap)


def build_world_map(
    alerts: list[OutbreakAlert],
    ref: Reference,
    t,
    country_name=lambda c: c,
    tiles: bool = True,
    today: date | None = None,
    risk_layer: tuple[str, dict, Path] | None = None,
    dark: bool = False,
    amr_layer: bool = True,
) -> folium.Map:
    """The same visual grammar as the patient map, for already-filtered reports, plus the
    known-resistance outlines (``amr_layer``)."""
    today = today or date.today()
    oldest = min((a.published for a in alerts if a.published), default=today)
    empty = Assessment(diseases=[], margin_days=0)
    return build_map(
        Patient(seen_on=today),
        empty,
        alerts,
        ref,
        t,
        country_name=country_name,
        show_all=True,
        tiles=tiles,
        recent_days=(today - oldest).days + 1,
        risk_layer=risk_layer,
        dark=dark,
        amr_layer=amr_layer,
    )
