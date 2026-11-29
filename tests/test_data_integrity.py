
import pytest
from processor import process_outbreaks

VALID_RECORD = {
    "id": 1,
    "disease": "Cholera",
    "country": "Nigeria",
    "cases": 100,
    "date": "2026-11-29",
    "source": "Synthetic test data",
    "synthetic": True
}


@pytest.mark.parametrize("field", [
    "disease",
    "country",
    "cases",
    "date",
    "source",
    "id"
])
def test_missing_fields(field):
    record = VALID_RECORD.copy()
    del record[field]

    result = process_outbreaks([record])

    assert result is not None


@pytest.mark.parametrize("field,value", [
    ("disease", None),
    ("disease", ""),
    ("disease", 123),
    ("country", None),
    ("country", ""),
    ("country", "Atlantis"),
    ("country", 123),
    ("cases", -100),
    ("cases", 0),
    ("cases", None),
    ("cases", "unknown"),
    ("cases", 2.5),
    ("cases", 10**20),
    ("cases", float("nan")),
    ("cases", float("inf")),
    ("date", "invalid"),
    ("date", "2026-02-30"),
    ("date", "2099-01-01"),
    ("date", None),
    ("source", ""),
    ("source", None)
])
def test_invalid_values(field, value):
    record = VALID_RECORD.copy()
    record[field] = value

    result = process_outbreaks([record])

    assert result is not None


def test_empty_dataset():
    result = process_outbreaks([])
    assert result is not None
