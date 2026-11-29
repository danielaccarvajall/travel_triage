import pytest

from outbreak_collector.enrich.geo import Gazetteer


@pytest.fixture(scope="module")
def alias_gazetteer():
    return Gazetteer(
        {
            "GB": "United Kingdom",
            "US": "United States",
            "CD": "Democratic Republic of the Congo",
            "CG": "Republic of the Congo",
            "CI": "Côte d'Ivoire",
            "TR": "Türkiye",
            "MM": "Myanmar",
            "SZ": "Eswatini",
            "CZ": "Czechia",
            "CV": "Cabo Verde",
            "TL": "Timor-Leste",
            "DE": "Germany",
        },
        [],
        [],
    )


unsupported_alias = pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="Alias is absent from the collector lookup"
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("UK", "GB"),
        pytest.param("U.K.", "GB", marks=unsupported_alias),
        ("USA", "US"),
        ("United States of America", "US"),
        ("DRC", "CD"),
        pytest.param("Congo-Kinshasa", "CD", marks=unsupported_alias),
        ("Congo-Brazzaville", "CG"),
        ("Ivory Coast", "CI"),
        ("Cote d’Ivoire", "CI"),
        ("Turkey", "TR"),
        ("Burma", "MM"),
        ("Swaziland", "SZ"),
        ("Czech Republic", "CZ"),
        ("Cape Verde", "CV"),
        pytest.param("East Timor", "TL", marks=unsupported_alias),
        ("germany", "DE"),
        ("GERMANY", "DE"),
        (" Germany ", "DE"),
        pytest.param("Deutschland", "DE", marks=unsupported_alias),
        pytest.param("Allemagne", "DE", marks=unsupported_alias),
        pytest.param("Alemania", "DE", marks=unsupported_alias),
        ("Atlantis", None),
        ("", None),
    ],
)
def test_country_normalisation(alias_gazetteer, value, expected):
    assert alias_gazetteer.country_code(value) == expected
