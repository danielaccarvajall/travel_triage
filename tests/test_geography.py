
import pytest
from processor import normalise_country


@pytest.mark.parametrize("input_name,expected", [
    ("UK", "United Kingdom"),
    ("U.K.", "United Kingdom"),
    ("USA", "United States"),
    ("United States of America", "United States"),
    ("DRC", "Democratic Republic of the Congo"),
    ("Congo-Kinshasa", "Democratic Republic of the Congo"),
    ("Congo-Brazzaville", "Republic of the Congo"),
    ("Ivory Coast", "Côte d'Ivoire"),
    ("Turkey", "Türkiye"),
    ("Burma", "Myanmar"),
    ("Swaziland", "Eswatini"),
    ("Czech Republic", "Czechia"),
    ("Cape Verde", "Cabo Verde"),
    ("East Timor", "Timor-Leste"),
    ("germany", "Germany"),
    ("GERMANY", "Germany"),
    (" Germany ", "Germany"),
    ("Deutschland", "Germany"),
    ("Allemagne", "Germany"),
    ("Alemania", "Germany")
])
def test_country_normalisation(input_name, expected):
    assert normalise_country(input_name) == expected
