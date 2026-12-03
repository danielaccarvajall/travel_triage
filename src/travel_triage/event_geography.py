"""Provenance-aware geographical compatibility for event linkage."""

import unicodedata
from dataclasses import dataclass

from travel_triage.alerts import AlertPlace, OutbreakAlert


@dataclass(frozen=True)
class GeographicMatch:
    country_code: str
    tier: str
    spatial_relation: str
    shared_regions: tuple[str, ...]
    shared_cities: tuple[str, ...]


def normalize_name(value: str | None) -> str:
    if not value:
        return ""

    value = unicodedata.normalize("NFKD", value.casefold())

    return " ".join(
        "".join(char for char in value if not unicodedata.combining(char)).replace("-", " ").split()
    )


def source_attributed(places: list[AlertPlace]) -> bool:
    return any(place.location_basis == "stated_by_source" for place in places)


def group_countries(
    alert: OutbreakAlert,
) -> dict[str, list[AlertPlace]]:
    groups: dict[str, list[AlertPlace]] = {}

    for place in alert.places:
        if place.country_code:
            code = place.country_code.strip().upper()

            if code:
                groups.setdefault(code, []).append(place)

    return groups


def compare_geography(
    first: OutbreakAlert,
    second: OutbreakAlert,
) -> tuple[GeographicMatch, ...]:

    groups_a = group_countries(first)
    groups_b = group_countries(second)

    shared = sorted(groups_a.keys() & groups_b.keys())
    matches = []

    for country in shared:
        places_a = groups_a[country]
        places_b = groups_b[country]

        attributed_a = source_attributed(places_a)
        attributed_b = source_attributed(places_b)

        if attributed_a and attributed_b:
            tier = "G1"
        elif attributed_a or attributed_b:
            tier = "G2"
        else:
            tier = "G3"

        regions_a = {normalize_name(p.admin1) for p in places_a if p.admin1}

        regions_b = {normalize_name(p.admin1) for p in places_b if p.admin1}

        # Require matching region as well as city name.
        cities_a = {
            (
                normalize_name(p.admin1),
                normalize_name(p.city),
            )
            for p in places_a
            if p.city and p.admin1
        }

        cities_b = {
            (
                normalize_name(p.admin1),
                normalize_name(p.city),
            )
            for p in places_b
            if p.city and p.admin1
        }

        shared_regions = regions_a & regions_b
        shared_city_pairs = cities_a & cities_b

        shared_cities = {city for _, city in shared_city_pairs}

        if shared_cities:
            relation = "city_match"
        elif shared_regions:
            relation = "region_match"
        elif regions_a and regions_b:
            relation = "disjoint_regions"
        else:
            relation = "country_only"

        matches.append(
            GeographicMatch(
                country_code=country,
                tier=tier,
                spatial_relation=relation,
                shared_regions=tuple(sorted(shared_regions)),
                shared_cities=tuple(sorted(shared_cities)),
            )
        )

    return tuple(matches)
