"""Data shapes shared by every part of the collector.

The flow is:  source  ->  RawItem  ->  (enrichment)  ->  Alert (+ Locations)

* ``RawItem`` is what a connector produces: the source's own record, lightly
  cleaned, with no interpretation yet (no disease, no coordinates).
* ``Alert`` is the normalised record we store: one alert per (source item,
  disease). It carries one or more ``Location`` objects because a single
  report often names several places (e.g. 8 provinces of DR Congo).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class SourceType(str, Enum):
    """Who produced the information. Drives the confidence shown to clinicians."""

    OFFICIAL = "official"    # public-health agency or government (WHO, CDC, ECDC, FCDO)
    SECONDARY = "secondary"  # curated aggregator that re-reports others (e.g. BEACON)
    NEWS = "news"            # crawled news, unconfirmed


CONFIDENCE_BY_SOURCE_TYPE = {
    SourceType.OFFICIAL: "high",
    SourceType.SECONDARY: "medium",
    SourceType.NEWS: "low",
}


class GeoPrecision(str, Enum):
    """How specific a location is. Ordered from most to least precise."""

    CITY = "city"
    ADMIN1 = "admin1"      # first-level region: state, province, governorate...
    COUNTRY = "country"
    NONE = "none"          # we could not place the alert at all

    @property
    def rank(self) -> int:
        return {"city": 0, "admin1": 1, "country": 2, "none": 3}[self.value]


@dataclass
class RawItem:
    """One record as published by a source, before enrichment."""

    source: str                      # connector name, e.g. "who_don"
    source_item_id: str              # stable id inside that source (URL, DON id...)
    title: str
    url: str
    published_at: datetime | None
    text: str                        # short text from the list/feed (summary)
    country_hints: list[str] = field(default_factory=list)  # names the source states explicitly
    severity: str | None = None      # e.g. CDC "Level 2"
    extra: dict = field(default_factory=dict)
    detail_text: str = ""            # longer text from the item's own page, if fetched

    @property
    def full_text(self) -> str:
        return f"{self.text} {self.detail_text}".strip()

    @property
    def content_hash(self) -> str:
        """Fingerprint of what the source *lists* (not the detail page).

        Used to tell whether a report changed since the last run, and so
        whether its detail page must be fetched again.
        """
        basis = f"{self.title}|{self.published_at}|{self.severity}|{self.text}"
        return hashlib.sha1(basis.encode("utf-8")).hexdigest()


@dataclass
class Location:
    country_code: str | None         # ISO 3166-1 alpha-2
    country_name: str | None
    admin1: str | None = None
    city: str | None = None
    lat: float | None = None
    lon: float | None = None
    precision: GeoPrecision = GeoPrecision.NONE
    method: str = ""                 # how we found it: "source_field", "title", "ner"...
    geonames_id: int | None = None


@dataclass
class Alert:
    source: str
    source_type: SourceType
    source_item_id: str
    title: str
    url: str
    published_at: datetime | None
    raw_text: str
    disease_id: str | None           # id from config/disease_reference.csv, None if unknown
    disease_name: str | None
    severity: str | None = None
    locations: list[Location] = field(default_factory=list)
    content_hash: str = ""           # copied from RawItem.content_hash

    @property
    def confidence(self) -> str:
        return CONFIDENCE_BY_SOURCE_TYPE[self.source_type]

    @property
    def alert_key(self) -> str:
        """Deterministic id used for de-duplication.

        Running the collector twice on the same report must not create a second
        row, so the key only depends on *what* the alert is (source, item,
        disease), never on when we fetched it.
        """
        basis = f"{self.source}|{self.source_item_id}|{self.disease_id or '-'}"
        return hashlib.sha1(basis.encode("utf-8")).hexdigest()

    @property
    def best_precision(self) -> GeoPrecision:
        if not self.locations:
            return GeoPrecision.NONE
        return min((loc.precision for loc in self.locations), key=lambda p: p.rank)
