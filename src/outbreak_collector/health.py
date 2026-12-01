"""Is the alert data fresh and are all sources working?

Used in three places:

* the scheduled workflow, after each collection (``python -m outbreak_collector
  health``): a non-zero exit opens or updates a GitHub issue, which e-mails the
  repository owner;
* a separate health workflow that runs even if collection itself never started
  (GitHub sometimes skips scheduled jobs);
* the clinician app, which shows a "data may be out of date" banner when
  ``report.stale`` is true.

It only reads the ``source_runs`` table, so it is fast and needs no network.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from .storage import AlertRepository

#: Data older than this is "stale". Each source is collected every 2 to 6
#: hours, so 24 hours means several runs in a row were missed or failed.
DEFAULT_MAX_AGE_HOURS = 24


@dataclass
class SourceHealth:
    source: str
    status: str | None  # "ok" / "error" of the last attempt
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    age_hours: float | None  # hours since last success (None = never succeeded)
    stale: bool
    error: str | None


@dataclass
class HealthReport:
    checked_at: datetime
    max_age_hours: float
    sources: list[SourceHealth] = field(default_factory=list)

    @property
    def stale(self) -> bool:
        """True if any source has no successful update within ``max_age_hours``
        (or there is no data at all)."""
        return not self.sources or any(s.stale for s in self.sources)

    @property
    def failing(self) -> list[str]:
        """Sources whose most recent attempt failed (even if data is still fresh)."""
        return [s.source for s in self.sources if s.status != "ok"]

    @property
    def healthy(self) -> bool:
        return not self.stale and not self.failing

    @property
    def oldest_success_at(self) -> datetime | None:
        times = [s.last_success_at for s in self.sources if s.last_success_at]
        return min(times) if times else None

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(stale=self.stale, failing=self.failing, healthy=self.healthy)
        return d

    def summary_markdown(self) -> str:
        """Plain table for the GitHub issue body."""
        lines = [
            f"Checked at {self.checked_at:%Y-%m-%d %H:%M} UTC. Data is stale after {self.max_age_hours:g} hours.",
            "",
            "| Source | Last attempt | Last success | Age (h) | Problem |",
            "|---|---|---|---|---|",
        ]
        for s in self.sources:
            problem = []
            if s.stale:
                problem.append("stale")
            if s.status != "ok":
                problem.append(f"last run failed: {s.error or 'unknown error'}")
            lines.append(
                f"| {s.source} | {_fmt(s.last_attempt_at)} | {_fmt(s.last_success_at)} | "
                f"{'' if s.age_hours is None else f'{s.age_hours:.1f}'} | {'; '.join(problem) or 'ok'} |"
            )
        if not self.sources:
            lines.append("| (none) | | | | no collection has ever been recorded |")
        return "\n".join(lines)


def _fmt(t: datetime | None) -> str:
    return f"{t:%Y-%m-%d %H:%M}" if t else "never"


def _utc(t: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; everything is stored in UTC.
    if t is None:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def check_health(
    database_url: str | AlertRepository,
    now: datetime | None = None,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    expected_sources: list[str] | None = None,
) -> HealthReport:
    """Build a HealthReport from the ``source_runs`` table.

    ``expected_sources``: sources that must appear; one that never ran counts
    as stale (so a newly added connector that silently never runs is noticed).
    """
    now = now or datetime.now(UTC)
    repo = database_url if isinstance(database_url, AlertRepository) else AlertRepository(database_url)
    rows = {r["source"]: r for r in repo.source_status()}
    for name in expected_sources or []:
        rows.setdefault(
            name,
            {
                "source": name,
                "status": None,
                "last_attempt_at": None,
                "last_success_at": None,
                "error": "never collected",
            },
        )
    report = HealthReport(checked_at=now, max_age_hours=max_age_hours)
    for name in sorted(rows):
        r = rows[name]
        last_success = _utc(r.get("last_success_at"))
        age = (now - last_success).total_seconds() / 3600 if last_success else None
        report.sources.append(
            SourceHealth(
                source=name,
                status=r.get("status"),
                last_attempt_at=_utc(r.get("last_attempt_at")),
                last_success_at=last_success,
                age_hours=age,
                stale=age is None or age > max_age_hours,
                error=r.get("error"),
            )
        )
    return report
