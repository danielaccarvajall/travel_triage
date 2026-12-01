"""Read outbreak alerts and source freshness from the collector's database.

The collector (Part A) writes ``data/alerts.db``; the app only reads it,
through the same ``AlertRepository`` class, so the database URL is configured
in one place (``TT_DATABASE_URL``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from outbreak_collector.storage import AlertRepository

SOURCE_LABELS = {
    "who_don": "WHO Disease Outbreak News",
    "cdc_notices": "CDC Travel Health Notices",
    "ecdc": "ECDC",
    "fcdo": "UK FCDO travel advice",
    "ukhsa": "UKHSA outbreaks under monitoring",
    "nathnac": "NaTHNaC TravelHealthPro",
    "paho": "PAHO Epidemiological Alerts",
}


@dataclass(frozen=True)
class AlertPlace:
    country_code: str | None
    country_name: str | None
    admin1: str | None
    city: str | None
    lat: float | None
    lon: float | None
    precision: str  # "city", "admin1", "country", "none"
    method: str = ""  # how the collector found it: "source_field", "title", "ner", "gazetteer"
    location_basis: str = ""  # collector's own label: stated_by_source / found_in_text / none

    @property
    def region_key(self) -> tuple[str, str] | None:
        if self.precision in {"city", "admin1"} and self.country_code and self.admin1:
            return self.country_code, self.admin1
        return None

    @property
    def coords_approximate(self) -> bool:
        """Region and country points are centres, not where cases were."""
        return self.precision != "city"

    @property
    def basis(self) -> str:
        """How sure we are of the place, as shown to the clinician.

        "country_source": the source itself states the country;
        "country_text" / "region_text" / "city_text": found automatically in
        the text (can be wrong); "none": not placed.
        """
        stated = self.location_basis == "stated_by_source" or (
            not self.location_basis and self.method == "source_field"
        )
        if self.precision == "country":
            return "country_source" if stated else "country_text"
        return {"admin1": "region_text", "city": "city_text"}.get(self.precision, "none")

    @property
    def label(self) -> str:
        return self.display_label()

    def display_label(
        self, country_name=None, unknown: str = "unknown place", *, compact: bool = False
    ) -> str:
        country = self.country_name
        if self.country_code and country_name:
            localized = country_name(self.country_code)
            if localized != self.country_code:
                country = localized
        if compact:
            detail = None if self.precision == "country" else self.city or self.admin1
            if detail == country:
                return country or unknown
            return ", ".join(p for p in (detail, country) if p) or unknown
        return ", ".join(p for p in (self.city, self.admin1, country) if p) or unknown


# Who publishes, and what kind of item it is. Two different questions:
# * authority: how much we trust the *publisher* (WHO is an official agency,
#   FCDO is official too but gives travel advice, news is unverified);
# * the item's own level (CDC "Level 2") is the *source's* travel-notice
#   classification. Neither is the patient's probability of infection.
DEFAULT_AUTHORITY = {"fcdo": "government_advisory"}
AUTHORITY_BY_SOURCE_TYPE = {"official": "official_agency", "secondary": "secondary", "news": "news"}
DEFAULT_KIND = {"fcdo": "travel_advice", "cdc_notices": "travel_notice"}
DEFAULT_LEVEL_SCALE = {"cdc_notices": "CDC travel notice level 1-4 (travel advisory, not infection risk)"}
CONFIDENCE_BY_SOURCE_TYPE = {"official": "high", "secondary": "medium", "news": "low"}


@dataclass
class OutbreakAlert:
    alert_id: int
    source: str
    source_type: str  # official / secondary / news
    confidence: str  # high / medium / low (derived from source type by the collector)
    disease_id: str | None
    disease_name: str | None
    severity: str | None  # the source's own level, e.g. CDC "Level 2"
    title: str
    url: str
    published: date | None
    places: list[AlertPlace] = field(default_factory=list)
    # Lifecycle fields. Read from the database when the collector provides
    # them; otherwise derived (authority, kind) or left unknown.
    source_authority: str = "official_agency"  # official_agency / government_advisory / secondary / news
    alert_kind: str = "outbreak_report"  # outbreak_report / travel_notice / travel_advice
    status: str = "unknown"  # active / closed / historical / unknown
    status_reason: str = ""
    level_scale: str = ""  # what the source's level means
    listed_by_source: bool | None = None  # False once it drops off the source's listing
    source_updated: date | None = None  # last modified by the source
    last_seen: date | None = None  # last time the collector saw it listed
    ends: date | None = None  # end of the event, if the source states it
    first_seen: date | None = None  # first collector observation

    @property
    def source_label(self) -> str:
        return SOURCE_LABELS.get(self.source, self.source)

    @property
    def is_advice(self) -> bool:
        """Travel advice (e.g. FCDO): context, not a report of cases."""
        return self.alert_kind == "travel_advice"


def _to_dt(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _to_date(value) -> date | None:
    dt = _to_dt(value) if value not in (None, "") else None
    return dt.date() if dt else None


def group_rows(rows: list[dict]) -> list[OutbreakAlert]:
    """The flat view has one row per (alert, place); group them per alert."""
    out: dict[int, OutbreakAlert] = {}
    for r in rows:
        a = out.get(r["alert_id"])
        if a is None:
            published = _to_dt(r["published_at"])
            src = r["source"]
            a = out[r["alert_id"]] = OutbreakAlert(
                alert_id=r["alert_id"],
                source=src,
                source_type=r["source_type"],
                confidence=r.get("confidence") or CONFIDENCE_BY_SOURCE_TYPE.get(r["source_type"], "high"),
                disease_id=r["disease_id"],
                disease_name=r["disease_name"],
                severity=r.get("alert_level") or r.get("severity"),
                title=r["title"],
                url=r["url"],
                published=published.date() if published else None,
                source_authority=r.get("source_authority")
                or DEFAULT_AUTHORITY.get(
                    src, AUTHORITY_BY_SOURCE_TYPE.get(r["source_type"], "official_agency")
                ),
                alert_kind=r.get("alert_kind") or DEFAULT_KIND.get(src, "outbreak_report"),
                status=r.get("status") or "unknown",
                status_reason=r.get("status_reason") or "",
                level_scale=r.get("alert_level_scale") or DEFAULT_LEVEL_SCALE.get(src, ""),
                listed_by_source=None if r.get("listed_by_source") is None else bool(r["listed_by_source"]),
                source_updated=_to_date(r.get("source_updated_at")),
                last_seen=_to_date(r.get("last_seen_at")),
                ends=_to_date(r.get("ends_at")),
                first_seen=_to_date(r.get("first_seen_at")),
            )
        if r.get("country_code") or r.get("lat") is not None:
            a.places.append(
                AlertPlace(
                    r["country_code"],
                    r["country_name"],
                    r["admin1"],
                    r["city"],
                    r["lat"],
                    r["lon"],
                    r["precision"] or "none",
                    r.get("method") or "",
                    r.get("location_basis") or "",
                )
            )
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
        now = now or datetime.now(UTC)
        last = self.last_success if self.last_success.tzinfo else self.last_success.replace(tzinfo=UTC)
        return (now - last).total_seconds() / 3600

    def freshness(self, now: datetime | None = None) -> str:
        """How current this source is, for the app's colour code.

        "fresh" (updated within LATE_HOURS), "late" (within STALE_HOURS),
        "stale" (older), "never" (no successful update) or "error" (the last
        run failed). Each source is collected every 2 to 6 hours, so 12 hours
        means at least one run was missed and 24 hours means several were.
        """
        age = self.age_hours(now)
        if age is None:
            return "never"
        if self.status and self.status != "ok":
            return "error"
        if age < LATE_HOURS:
            return "fresh"
        return "late" if age < STALE_HOURS else "stale"


LATE_HOURS = 12
STALE_HOURS = 24


def load_alerts(database_url: str) -> tuple[list[OutbreakAlert], list[SourceStatus]]:
    repo = AlertRepository(database_url)
    alerts = group_rows(repo.flat_rows())
    status = [
        SourceStatus(r["source"], _to_dt(r["last_success_at"]), r["status"], r["error"])
        for r in repo.source_status()
    ]
    return alerts, status
