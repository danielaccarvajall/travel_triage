"""Which sources a scheduled (hourly) run collects."""

from datetime import UTC, datetime, timedelta

from outbreak_collector.scheduler import due_sources, load_schedule

NOW = datetime(2026, 11, 25, 14, 17, tzinfo=UTC)
SCHEDULE = {"defaults": {"interval_hours": 6}, "sources": {"who_don": {"interval_hours": 2}}}


class FakeRepo:
    def __init__(self, last_attempts):
        self.last_attempts = last_attempts

    def source_status(self):
        return [{"source": s, "last_attempt_at": t} for s, t in self.last_attempts.items()]


def test_never_collected_source_is_due():
    assert due_sources(FakeRepo({}), ["who_don"], now=NOW, schedule=SCHEDULE) == ["who_don"]


def test_source_is_due_once_its_interval_has_passed():
    repo = FakeRepo({"who_don": NOW - timedelta(hours=3), "fcdo": NOW - timedelta(hours=3)})
    # who_don every 2 h is due; fcdo uses the 6 h default and is not.
    assert due_sources(repo, ["who_don", "fcdo"], now=NOW, schedule=SCHEDULE) == ["who_don"]


def test_run_starting_a_few_minutes_early_still_collects():
    # Collected at 12:20, next hourly wake-up at 14:17 (1 h 57 min later):
    # it must not wait until 15:17.
    repo = FakeRepo({"who_don": datetime(2026, 11, 25, 12, 20, tzinfo=UTC)})
    assert due_sources(repo, ["who_don"], now=NOW, schedule=SCHEDULE) == ["who_don"]


def test_recently_collected_source_is_not_due():
    repo = FakeRepo({"who_don": NOW - timedelta(minutes=50)})
    assert due_sources(repo, ["who_don"], now=NOW, schedule=SCHEDULE) == []


def test_naive_timestamps_from_sqlite_are_treated_as_utc():
    repo = FakeRepo({"who_don": (NOW - timedelta(hours=3)).replace(tzinfo=None)})
    assert due_sources(repo, ["who_don"], now=NOW, schedule=SCHEDULE) == ["who_don"]


def test_shipped_schedule_has_positive_intervals():
    schedule = load_schedule()
    assert schedule["defaults"]["interval_hours"] > 0
    for cfg in schedule.get("sources", {}).values():
        assert cfg["interval_hours"] > 0
