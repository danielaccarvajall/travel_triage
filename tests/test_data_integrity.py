"""Exercise the flat alert-view contract consumed by the clinician app."""

from datetime import date, datetime

import pytest

from travel_triage.alerts import group_rows

PUBLISHED = "2026-11-29T00:00:00+00:00"


def flat_alert_row(alert_id=1, country=("NG", "Nigeria"), disease=("cholera", "Cholera")):
    country_code, country_name = country
    disease_id, disease_name = disease
    return {
        "alert_id": alert_id,
        "source": "synthetic",
        "source_type": "official",
        "title": f"Synthetic report {alert_id}",
        "url": f"https://example.invalid/{alert_id}",
        "published_at": PUBLISHED,
        "disease_id": disease_id,
        "disease_name": disease_name,
        "country_code": country_code,
        "country_name": country_name,
        "admin1": None,
        "city": None,
        "lat": None,
        "lon": None,
        "precision": "country",
        "method": "source_field",
    }


@pytest.mark.parametrize(
    "field",
    [
        "alert_id",
        "source",
        "source_type",
        "title",
        "url",
        "published_at",
        "disease_id",
        "disease_name",
        "country_name",
        "admin1",
        "city",
        "lat",
        "lon",
        "precision",
    ],
)
def test_missing_required_flat_view_column_identifies_column(field):
    row = flat_alert_row()
    del row[field]

    with pytest.raises(KeyError) as exc:
        group_rows([row])

    assert exc.value.args == (field,)


@pytest.mark.parametrize("value", ["invalid", "2026-02-30"])
def test_malformed_publication_date_is_rejected(value):
    row = flat_alert_row()
    row["published_at"] = value

    with pytest.raises(ValueError):
        group_rows([row])


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, None), (datetime.fromisoformat(PUBLISHED), date(2026, 11, 29)), ("2099-01-01", date(2099, 1, 1))],
)
def test_supported_publication_values(value, expected):
    row = flat_alert_row()
    row["published_at"] = value

    (alert,) = group_rows([row])

    assert alert.published == expected


def test_unmatched_disease_and_unlocated_alert_are_retained():
    row = flat_alert_row(country=(None, None), disease=(None, None))
    row["precision"] = None

    (alert,) = group_rows([row])

    assert alert.alert_id == row["alert_id"]
    assert (alert.disease_id, alert.disease_name, alert.places) == (None, None, [])


def test_empty_dataset():
    assert group_rows([]) == []
