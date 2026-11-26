"""Source-specific outbreak collection scheduling."""

import tomllib
from datetime import UTC, datetime

from .config import PROJECT_ROOT

SCHEDULE_PATH = PROJECT_ROOT / "config" / "collection_schedule.toml"

#: A source counts as due this many hours before its interval has fully passed.
#: The workflow wakes up every hour, and GitHub starts each run a few minutes
#: earlier or later than the last one. Without this slack a source collected at
#: 12:20 would not be due at 14:17 (1.95 h later) and would wait until 15:17.
EARLY_SLACK_HOURS = 0.25


def load_schedule():
    """Load source-specific collection intervals."""
    with SCHEDULE_PATH.open("rb") as f:
        return tomllib.load(f)


def interval_hours(source, schedule):
    """Return the configured interval for a source."""
    default = schedule["defaults"]["interval_hours"]

    interval = schedule.get("sources", {}).get(source, {}).get("interval_hours", default)

    if interval <= 0:
        raise ValueError(f"Invalid collection interval for {source}")

    return interval


def due_sources(repo, available_sources, now=None, schedule=None):
    """Identify sources that are due for collection."""
    now = now or datetime.now(UTC)
    schedule = schedule or load_schedule()

    rows = {row["source"]: row for row in repo.source_status()}

    due = []

    for source in available_sources:
        row = rows.get(source, {})
        last_attempt = row.get("last_attempt_at")

        if last_attempt is None:
            due.append(source)
            continue

        if last_attempt.tzinfo is None:
            last_attempt = last_attempt.replace(tzinfo=UTC)

        elapsed = (now - last_attempt).total_seconds() / 3600

        if elapsed >= interval_hours(source, schedule) - EARLY_SLACK_HOURS:
            due.append(source)

    return due
