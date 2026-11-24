"""Typed places: towns, regions, parks and sites, typos, accents. Found from QA with real itineraries."""

from __future__ import annotations

import pytest

from travel_triage.places import _one_edit, default_gazetteer


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


@pytest.mark.parametrize(
    "country, typed, expected",
    [
        ("CO", "bogota", "Bogotá"),  # accents and case ignored
        ("CO", "Bogtoa", "Bogotá"),  # swapped letters
        ("NG", "Lagso", "Lagos"),
        ("IN", "Dehli", "Delhi"),
        ("CO", "Medelin", "Medellín"),  # missing letter
        ("KE", "Nairobbi", "Nairobi"),  # extra letter
        ("TH", "Chang Mai", "Chiang Mai"),
        ("BR", "Rio", "Rio de Janeiro"),  # alias: short form
        ("CO", "Cartagena de Indias", "Cartagena"),
        ("TH", "Koh Phangan", "Ko Pha Ngan"),
        ("PH", "Palawan", "Puerto Princesa"),
        ("ID", "Ubud, Bali", "Ubud"),
    ],
)
def test_typed_place_is_found(gaz, country, typed, expected):
    hit = gaz.find(country, typed)
    assert hit is not None and hit.name == expected


@pytest.mark.parametrize(
    "country, site, elevation",
    [("PE", "Machu Picchu", 2430), ("KE", "Masai Mara", 1600), ("ZA", "Kruger", 300), ("NP", "Lukla", 2860)],
)
def test_parks_and_sites_have_coordinates_and_elevation(gaz, country, site, elevation):
    hit = gaz.find(country, site)
    assert hit is not None and hit.kind == "site" and hit.elevation_m == elevation


def test_region_typed_after_the_town_picks_that_town(gaz):
    hit = gaz.find("CO", "Buenaventura, Valle del Cauca")
    assert hit.admin1.startswith("Valle del Cauca")


def test_nonsense_and_short_names_are_not_guessed(gaz):
    assert gaz.find("CO", "Xqzzyville") is None
    assert gaz.find("GB", "Lon") is None  # too short to correct safely
    assert gaz.find("XX", "Nowhere") is None


def test_locate_records_what_the_place_was_read_as(gaz):
    from app_helpers import stop

    s = gaz.locate(stop("CO", 10, 5, place="Bogtoa"))
    assert s.place_found and s.place_matched == "Bogotá" and s.elevation_m and s.elevation_m > 2500


def test_one_edit():
    assert _one_edit("bogtoa", "bogota") and _one_edit("medelin", "medellin") and _one_edit("parisx", "paris")
    assert not _one_edit("lima", "lama x") and not _one_edit("abcd", "dcba")
