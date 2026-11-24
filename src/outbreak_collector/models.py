"""Data shapes shared by every part of the collector.

The flow is:  source  ->  RawItem  ->  (enrichment)  ->  Alert (+ Locations)

* ``RawItem`` is what a connector produces: the source's own record, lightly
  cleaned, with no interpretation yet (no disease, no coordinates).
* ``Alert`` is the normalised record we store: one alert per (source item,
  disease). It carries one or more ``Location`` objects because a single
  report often names several places (e.g. 8 provinces of DR Congo).

Three ideas are kept deliberately separate, because mixing them misleads a
clinician:

* **Who says it** (``source_authority``): a public-health agency, a
  government travel advisory, a secondary aggregator or the news.
* **What kind of document it is** (``alert_kind``): an outbreak report, a
  travel health notice, or general travel advice.
* **The source's own level** (``alert_level``), e.g. CDC "Level 2". This is
  the publisher's classification of the *travel advisory*, not a probability
  that a given patient is infected, and it is only comparable within the same
  source (``alert_level_scale`` says which scale it is).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class SourceType(str, Enum):
    """Broad origin of the information."""

    OFFICIAL = "official"    # public-health agency or government
    SECONDARY = "secondary"  # curated aggregator that re-reports others (e.g. BEACON)
    NEWS = "news"            # crawled news, unconfirmed


class SourceAuthority(str, Enum):
    """Who publishes the information (reliability of the publisher)."""

    OFFICIAL_AGENCY = "official_agency"          # WHO, CDC, ECDC: public-health agencies
    GOVERNMENT_ADVISORY = "government_advisory"  # FCDO: foreign-office travel advice
    SECONDARY = "secondary"
    NEWS = "news"


class AlertKind(str, Enum):
    """What kind of document the alert comes from."""

    OUTBREAK_REPORT = "outbreak_report"  # epidemiological report of an event (WHO DON, ECDC)
    TRAVEL_NOTICE = "travel_notice"      # health notice for travellers with a level (CDC)
    TRAVEL_ADVICE = "travel_advice"      # general travel/safety advice mentioning a disease (FCDO)


class AlertStatus(str, Enum):
    ACTIVE = "active"          # the source currently lists it as active
    CLOSED = "closed"          # the source says it is over / not active
    HISTORICAL = "historical"  # old, or superseded by a newer update of the same source
    UNKNOWN = "unknown"        # the source does not say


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
    alert_level: str | None = None   # the source's own level, e.g. CDC "Level 2"
    source_updated_at: datetime | None = None  # last modification according to the source
    status: AlertStatus | None = None          # only when the source states it
    status_reason: str | None = None
    ends_at: datetime | None = None            # only when the source states it
    extra: dict = field(default_factory=dict)
    detail_text: str = ""            # longer text from the item's own page, if fetched

    @property
    def full_text(self) -> str:
        return f"{self.text} {self.detail_text}".strip()

    @property
    def content_hash(self) -> str:
        """Fingerprint of what the source *lists* (not the detail page).

        Used to tell whether a report changed since the last run, and so
        whether it must be re-processed and its detail page fetched again.
        """
        basis = "|".join(str(x) for x in (
            self.title, self.published_at, self.source_updated_at, self.alert_level,
            self.status.value if self.status else None, self.ends_at, self.text,
        ))
        return hashlib.sha1(basis.encode("utf-8")).hexdigest()


# How a location was found -> what the user should be told about it.
STATED_BY_SOURCE_METHODS = {"source_field"}


@dataclass
class Location:
    country_code: str | None         # ISO 3166-1 alpha-2
    country_name: str | None
    admin1: str | None = None
    city: str | None = None
    lat: float | None = None
    lon: float | None = None
    precision: GeoPrecision = GeoPrecision.NONE
    method: str = ""                 # "source_field", "title", "ner", "gazetteer"
    geonames_id: int | None = None

    @property
    def location_basis(self) -> str:
        """``stated_by_source``: the publisher names this place in a structured
        field (WHO title, CDC country list, FCDO country). ``found_in_text``: we
        extracted it automatically from the text, so it can be wrong."""
        if self.precision is GeoPrecision.NONE:
            return "none"
        return "stated_by_source" if self.method in STATED_BY_SOURCE_METHODS else "found_in_text"

    @property
    def coords_approximate(self) -> bool:
        """Only city coordinates are a real point. Region and country
        coordinates are a population-weighted centre and must not be shown as
        the location of the outbreak."""
        return self.precision is not GeoPrecision.CITY


@dataclass
class Alert:
    source: str
    source_type: SourceType
    source_authority: SourceAuthority
    alert_kind: AlertKind
    source_item_id: str
    title: str
    url: str
    published_at: datetime | None
    raw_text: str
    disease_id: str | None           # id from config/disease_reference.csv, None if unknown
    disease_name: str | None
    alert_level: str | None = None
    alert_level_scale: str | None = None
    source_updated_at: datetime | None = None
    status: AlertStatus = AlertStatus.UNKNOWN
    status_reason: str | None = None
    ends_at: datetime | None = None
    locations: list[Location] = field(default_factory=list)
    content_hash: str = ""           # copied from RawItem.content_hash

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
