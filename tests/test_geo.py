from outbreak_collector.models import GeoPrecision


def places(locs):
    return {(loc.country_code, loc.admin1, loc.city, loc.precision) for loc in locs}


class TestGazetteer:
    def test_official_country_names(self, gazetteer):
        assert gazetteer.country_code("Democratic Republic of the Congo") == "CD"
        assert gazetteer.country_code("United States of America") == "US"
        assert gazetteer.country_code("Côte d'Ivoire (Ivory Coast)") == "CI"
        assert gazetteer.country_code("Syrian Arab Republic") == "SY"
        assert gazetteer.country_code("Atlantis") is None

    def test_countries_in_text(self, gazetteer):
        assert gazetteer.countries_in("Cases in Kenya and the DRC, none in Nigeria") == ["KE", "CD", "NG"]

    def test_admin1_french_alias(self, gazetteer):
        assert gazetteer.admin1("CD", "Nord-Kivu").name == "North Kivu"

    def test_admin1_scan_ignores_region_named_like_country(self, gazetteer):
        # Panama has a province "Panamá"; in text, "Panama" means the country.
        assert gazetteer.admin1_mentions("PA", "Malaria in Panama") == []


class TestResolverWithoutNer:
    def test_country_from_source_field(self, resolver_no_ner):
        locs = resolver_no_ner.resolve("MERS – Qatar", "Two cases.", ["Qatar"])
        assert places(locs) == {("QA", None, None, GeoPrecision.COUNTRY)}
        assert locs[0].method == "source_field"
        assert locs[0].location_basis == "stated_by_source"
        assert locs[0].coords_approximate  # a country centroid is not the outbreak's location
        assert locs[0].lat is not None

    def test_region_found_by_dictionary_scan(self, resolver_no_ner):
        title = "Ebola Bundibugyo Virus Disease in Haut-Uélé and Tshopo Provinces of the Democratic Republic of the Congo"
        locs = resolver_no_ner.resolve(title, "", [])
        assert {(loc.admin1, loc.precision) for loc in locs} == {
            ("Haut-Uele", GeoPrecision.ADMIN1),
            ("Tshopo", GeoPrecision.ADMIN1),
        }
        assert all(loc.location_basis == "found_in_text" and loc.coords_approximate for loc in locs)

    def test_source_countries_exclude_context_countries(self, resolver_no_ner):
        locs = resolver_no_ner.resolve("Cholera – Nigeria", "Similar to the outbreak in Kenya.", ["Nigeria"])
        assert {loc.country_code for loc in locs} == {"NG"}

    def test_no_place_gives_no_location(self, resolver_no_ner):
        assert resolver_no_ner.resolve("Weekly respiratory overview EU/EEA", "", []) == []


class TestResolverWithNer:
    def test_city_inside_source_country(self, resolver):
        locs = resolver.resolve(
            "Ebola Bundibugyo Virus Disease in Kenya",
            "Cases of Ebola were confirmed in Nairobi, Kenya.",
            ["Kenya"],
        )
        assert ("KE", "Nairobi Area", "Nairobi", GeoPrecision.CITY) in places(locs) or any(
            loc.city == "Nairobi" and loc.precision is GeoPrecision.CITY for loc in locs
        )

    def test_region_wins_over_small_namesake_city(self, resolver):
        # Oregon, Ohio is a city; "Oregon" in a US report means the state.
        locs = resolver.resolve(
            "H5N1 – United States", "A human case was reported in Oregon.", ["United States"]
        )
        assert any(loc.admin1 == "Oregon" and loc.precision is GeoPrecision.ADMIN1 for loc in locs)

    def test_region_dropped_when_city_inside_it(self, resolver):
        locs = resolver.resolve(
            "H5N1 – United States of America",
            "The case lives in Yakima County, Washington.",
            ["United States of America"],
        )
        cities = [loc for loc in locs if loc.precision is GeoPrecision.CITY]
        regions = [loc for loc in locs if loc.precision is GeoPrecision.ADMIN1]
        assert any(c.city == "Yakima" for c in cities)
        assert all(not c.coords_approximate and c.location_basis == "found_in_text" for c in cities)
        assert not any(r.admin1 == "Washington" for r in regions)

    def test_ner_finds_country_when_source_gives_none(self, resolver):
        locs = resolver.resolve("Seasonal dengue report", "Locally acquired cases in Italy and France.", [])
        assert {loc.country_code for loc in locs} == {"IT", "FR"}

    def test_disease_names_are_not_places(self, resolver):
        locs = resolver.resolve("Bundibugyo virus disease", "Bundibugyo virus spreads.", ["Kenya"])
        assert {loc.country_code for loc in locs} == {"KE"}


def test_multi_country_name_prefers_region(resolver):
    # "Santa Cruz" is a Bolivian department and a small Brazilian town.
    locs = resolver.resolve("Chikungunya – Multi-country", "Cases rose in Santa Cruz.", ["Brazil", "Bolivia"])
    assert not any(loc.city == "Santa Cruz" for loc in locs)
