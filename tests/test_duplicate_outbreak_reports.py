
from processor import deduplicate_outbreaks


def test_exact_duplicates():
    record = {
        "disease": "Cholera",
        "country": "Nigeria",
        "cases": 200,
        "date": "2026-11-29",
        "source": "WHO",
        "synthetic": True
    }

    data = [record.copy() for _ in range(10000)]

    result = deduplicate_outbreaks(data)

    assert len(result) == 1


def test_different_countries():
    data = [
        {
            "disease": "Cholera",
            "country": "Nigeria"
        },
        {
            "disease": "Cholera",
            "country": "Kenya"
        }
    ]

    result = deduplicate_outbreaks(data)

    assert len(result) == 2
