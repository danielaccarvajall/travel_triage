"""Read outbreak alerts and source freshness from the collector's database.

The collector (Part A) writes ``data/alerts.db``; the app only reads it,
through the same ``AlertRepository`` class, so the database URL is configured
in one place (``TT_DATABASE_URL``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from outbreak_collector.storage import AlertRepository

SOURCE_LABELS = {
    "who_don": "WHO Disease Outbreak News",
    "cdc_notices": "CDC Travel Health Notices",
    "ecdc": "ECDC",
    "fcdo": "UK FCDO travel advice",
}


@dataclass(frozen=True)
class AlertPlace:
    country_code: str | None
    country_name: str | None
    admin1: str | None
    city: str | None
    lat: float | None
    lon: float | None
    precision: str              # "city", "admin1", "country", "none"

    @property
    def label(self) -> str:
        return ", ".join(p for p in (self.city, self.admin1, self.country_name) if p) or "unknown place"


@dataclass
class OutbreakAlert:
    alert_id: int
    source: str
    source_type: str            # official / secondary / news
    confidence: str             # high / medium / low
    disease_id: str | None
    disease_name: str | None
    severity: str | None
    title: str
    url: str
    published: date | None
    places: list[AlertPlace] = field(default_factory=list)

    @property
    def source_label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)


def _to_dt(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def group_rows(rows: list[dict]) -> list[OutbreakAlert]:
    """The flat view has one row per (alert, place); group them per alert."""
    out: dict[int, OutbreakAlert] = {}
    for r in rows:
        a = out.get(r["alert_id"])
        if a is None:
            published = _to_dt(r["published_at"])
            a = out[r["alert_id"]] = OutbreakAlert(
                alert_id=r["alert_id"], source=r["source"], source_type=r["source_type"],
                confidence=r["confidence"], disease_id=r["disease_id"], disease_name=r["disease_name"],
                severity=r["severity"], title=r["title"], url=r["url"],
                published=published.date() if published else None,
            )
        if r.get("country_code") or r.get("lat") is not None:
            a.places.append(AlertPlace(r["country_code"], r["country_name"], r["admin1"], r["city"],
                                       r["lat"], r["lon"], r["precision"] or "none"))
    return list(out.values())


@dataclass
class SourceStatus:
    source: str
    last_success: datetime | None
    status: str | None
    error: str | None

    @property
    def label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)

    def age_hours(self, now: datetime | None = None) -> float | None:
        if not self.last_success:
            return None
        now = now or datetime.now(timezone.utc)
        last = self.last_success if self.last_success.tzinfo else self.last_success.replace(tzinfo=timezone.utc)
        return (now - last).total_seconds() / 3600


def load_alerts(database_url: str) -> tuple[list[OutbreakAlert], list[SourceStatus]]:
    repo = AlertRepository(database_url)
    alerts = group_rows(repo.flat_rows())
    status = [
        SourceStatus(r["source"], _to_dt(r["last_success_at"]), r["status"], r["error"])
        for r in repo.source_status()
    ]
    return alerts, status
