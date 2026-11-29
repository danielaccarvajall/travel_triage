from dataclasses import replace

import pytest
from test_storage_pipeline import make_alert

from outbreak_collector.models import GeoPrecision, Location
from outbreak_collector.storage import AlertRepository


@pytest.fixture
def memory_repo():
    repo = AlertRepository("sqlite:///:memory:")
    try:
        repo.init_schema()
        yield repo
    finally:
        repo.engine.dispose()


def synthetic_alert(item_id, country_code, country_name):
    return replace(
        make_alert(),
        source="synthetic",
        source_item_id=item_id,
        title="Synthetic cholera report",
        url=f"https://example.invalid/{item_id}",
        disease_id="cholera",
        disease_name="Cholera",
        locations=[
            Location(country_code, country_name, precision=GeoPrecision.COUNTRY, method="source_field")
        ],
    )


def test_exact_duplicates(memory_repo):
    record = synthetic_alert("report-1", "NG", "Nigeria")
    result = memory_repo.upsert_alerts([replace(record) for _ in range(10_000)])

    assert (result.new, result.updated, result.unchanged, result.removed) == (1, 0, 9_999, 0)
    assert memory_repo.count_alerts() == 1
    (row,) = memory_repo.flat_rows()
    assert (row["disease_id"], row["country_code"]) == ("cholera", "NG")


def test_separate_reports_in_different_countries(memory_repo):
    nigeria = synthetic_alert("report-1", "NG", "Nigeria")
    kenya = synthetic_alert("report-2", "KE", "Kenya")

    result = memory_repo.upsert_alerts([nigeria, kenya])

    assert (result.new, result.updated, result.unchanged, result.removed) == (2, 0, 0, 0)
    assert memory_repo.count_alerts() == 2
    assert {(row["disease_id"], row["country_code"]) for row in memory_repo.flat_rows()} == {
        ("cholera", "NG"),
        ("cholera", "KE"),
    }


def test_multi_country_report_keeps_both_locations(memory_repo):
    report = synthetic_alert("report-1", "NG", "Nigeria")
    report.locations.append(Location("KE", "Kenya", precision=GeoPrecision.COUNTRY, method="source_field"))

    assert memory_repo.upsert_alerts([report, report]).unchanged == 1
    assert memory_repo.count_alerts() == 1
    assert {row["country_code"] for row in memory_repo.flat_rows()} == {"NG", "KE"}

