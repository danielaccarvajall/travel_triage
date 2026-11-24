"""Data freshness check used by the workflows and the app banner."""

from datetime import UTC, datetime, timedelta

import pytest

from outbreak_collector.health import check_health
from outbreak_collector.storage import AlertRepository

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


@pytest.fixture
def repo():
    r = AlertRepository("sqlite:///:memory:")
    r.init_schema()
    return r


def record(repo, source, ok, at, error=None):
    # record_run stamps "now"; we then move the timestamps to the time we want.
    from sqlalchemy import update

    from outbreak_collector.storage.repository import source_runs

    repo.record_run(source, ok=ok, error=error)
    values = {"last_attempt_at": at}
    if ok:
        values["last_success_at"] = at
    with repo.engine.begin() as conn:
        conn.execute(update(source_runs).where(source_runs.c.source == source).values(**values))


def test_fresh_and_ok_is_healthy(repo):
    record(repo, "who_don", True, NOW - timedelta(hours=5))
    report = check_health(repo, now=NOW)
    assert report.healthy and not report.stale and report.failing == []
    assert report.sources[0].age_hours == pytest.approx(5)


def test_old_success_is_stale(repo):
    record(repo, "cdc_notices", True, NOW - timedelta(hours=30))
    report = check_health(repo, now=NOW)
    assert report.stale and not report.healthy


def test_recent_failure_is_reported_even_if_data_is_fresh(repo):
    record(repo, "ecdc", True, NOW - timedelta(hours=2))
    record(repo, "ecdc", False, NOW - timedelta(hours=1), error="HTTPError: 429")
    report = check_health(repo, now=NOW)
    assert not report.stale and report.failing == ["ecdc"]
    assert "429" in report.summary_markdown()


def test_expected_source_that_never_ran_is_stale(repo):
    record(repo, "who_don", True, NOW - timedelta(hours=1))
    report = check_health(repo, now=NOW, expected_sources=["who_don", "fcdo"])
    fcdo = next(s for s in report.sources if s.source == "fcdo")
    assert fcdo.stale and fcdo.last_success_at is None and report.stale


def test_empty_database_is_stale(repo):
    assert check_health(repo, now=NOW).stale


def test_report_serialises(repo):
    record(repo, "who_don", True, NOW - timedelta(hours=1))
    d = check_health(repo, now=NOW).to_dict()
    assert d["healthy"] is True and d["sources"][0]["source"] == "who_don"
