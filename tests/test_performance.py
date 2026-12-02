import os
import time
import tracemalloc
from itertools import cycle, islice, product

import pytest
from test_data_integrity import flat_alert_row

from travel_triage.alerts import group_rows
from travel_triage.places import default_gazetteer


@pytest.fixture(scope="module")
def combinations(diseases):
    countries = default_gazetteer().country_options()
    disease_pairs = [(disease.id, disease.name) for disease in diseases.diseases.values()]
    return list(product(countries, disease_pairs))


def generate_outbreak_rows(combinations, n):
    return [
        flat_alert_row(alert_id, country, disease)
        for alert_id, (country, disease) in enumerate(islice(cycle(combinations), n), start=1)
    ]


def assert_grouped_rows(rows, alerts):
    assert len(alerts) == len(rows)
    for row, alert in zip(rows, alerts, strict=True):
        assert (alert.alert_id, alert.disease_id, alert.disease_name) == (
            row["alert_id"],
            row["disease_id"],
            row["disease_name"],
        )
        (place,) = alert.places
        assert (place.country_code, place.country_name) == (row["country_code"], row["country_name"])


def test_all_configured_country_disease_combinations(combinations):
    rows = generate_outbreak_rows(combinations, len(combinations))

    assert len({(row["country_code"], row["disease_id"]) for row in rows}) == len(combinations)
    assert_grouped_rows(rows, group_rows(rows))


@pytest.mark.parametrize(
    "n",
    [
        100,
        1_000,
        10_000,
        100_000,
        pytest.param(
            1_000_000,
            marks=pytest.mark.skipif(
                os.getenv("TT_RUN_MILLION_ROW_STRESS") != "1",
                reason="set TT_RUN_MILLION_ROW_STRESS=1 to run the high-memory case",
            ),
        ),
    ],
)
def test_large_dataset(combinations, n):
    rows = generate_outbreak_rows(combinations, n)
    start = time.perf_counter()
    alerts = group_rows(rows)
    elapsed = time.perf_counter() - start
    assert_grouped_rows(rows, alerts)
    del alerts

    tracemalloc.start()
    try:
        alerts = group_rows(rows)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(alerts) == n
    print(
        f"{n:,} rows: {elapsed:.4f}s ({n / elapsed:,.0f} rows/s), {peak / 1024**2:.2f} MiB peak Python allocations"
    )
