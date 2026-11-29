
import pytest
from extractor import extract_outbreak


@pytest.mark.parametrize("text,disease,country", [
    (
        "A cholera outbreak has been confirmed in Nigeria.",
        "Cholera",
        "Nigeria"
    ),
    (
        "Kenya reports 120 new malaria cases.",
        "Malaria",
        "Kenya"
    ),
    (
        "Germany confirms an outbreak of measles.",
        "Measles",
        "Germany"
    ),
    (
        "An outbreak of Ebola has been confirmed "
        "in the Democratic Republic of the Congo.",
        "Ebola virus disease",
        "Democratic Republic of the Congo"
    ),
    (
        "Les autorités françaises ont confirmé "
        "une épidémie de rougeole en France.",
        "Measles",
        "France"
    ),
    (
        "In Deutschland wurde ein Masernausbruch bestätigt.",
        "Measles",
        "Germany"
    )
])
def test_extraction(text, disease, country):
    result = extract_outbreak(text)

    assert result["disease"] == disease
    assert result["country"] == country



@pytest.mark.parametrize("text", [
    "No Ebola cases have been reported in Germany.",
    "A hypothetical cholera outbreak was simulated.",
    "The 2014 Ebola outbreak has ended.",
    "Researchers are developing a malaria vaccine.",
    "Officials have ruled out a suspected case of Ebola.",
    "The country is preparing for a possible pandemic."
])
def test_false_positive_outbreaks(text):
    result = extract_outbreak(text)

    assert not result or result.get("active") is False
