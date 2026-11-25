"""The common interface every source connector implements.

Each connector is split in two steps on purpose:

* ``fetch(http)`` does the network I/O and returns the raw payload(s).
* ``parse(payload)`` is a pure function: payload in, ``RawItem`` list out.

Because ``parse`` never touches the network, the tests can feed it a saved
copy of a real response and check the output, quickly and offline. Adding a
new source (ReliefWeb, BEACON, news...) means writing one new subclass; the
rest of the pipeline does not change.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any

from bs4 import BeautifulSoup

from ..http import PoliteHttpClient
from ..models import AlertKind, AlertStatus, RawItem, SourceAuthority, SourceType


class Connector(ABC):
    #: short machine name, also stored in the database
    name: str
    #: human readable name for the dashboard
    label: str
    source_type: SourceType = SourceType.OFFICIAL
    #: who publishes it (reliability of the publisher)
    source_authority: SourceAuthority = SourceAuthority.OFFICIAL_AGENCY
    #: what kind of document it is
    alert_kind: AlertKind = AlertKind.OUTBREAK_REPORT
    #: explains ``alert_level`` values, or None if the source has no levels
    alert_level_scale: str | None = None
    #: licence / terms summary, shown next to the data
    licence: str = ""
    #: keep items where no disease from our table was recognised?
    keep_unmatched: bool = True

    #: True if one run sees *everything the source currently lists* (CDC
    #: notices page, FCDO index). Only then does "no longer listed" mean
    #: something. WHO (latest 50) and ECDC (first pages) are partial windows,
    #: so an item dropping out of them says nothing about the outbreak.
    listing_is_complete: bool = False
    #: what an item becomes when it disappears from a complete listing
    delisted_status: AlertStatus = AlertStatus.UNKNOWN
    delisted_reason: str = "No longer listed by the source; the source does not say whether it has ended."

    #: does this source have per-item pages worth reading (more place names)?
    has_details: bool = False

    @abstractmethod
    def fetch(self, http: PoliteHttpClient) -> Any:
        """Download the raw payload(s) from the source."""

    @abstractmethod
    def parse(self, payload: Any) -> list[RawItem]:
        """Turn a raw payload into RawItems. Must not do network I/O."""

    def collect(self, http: PoliteHttpClient) -> list[RawItem]:
        return self.parse(self.fetch(http))

    def fetch_detail(self, http: PoliteHttpClient, item: RawItem) -> RawItem:
        """Fill ``item.detail_text`` from the item's own page.

        Only called for items that are new or changed since the last run, so
        a source is not re-crawled every six hours.
        """
        item.detail_text = self.parse_detail(http.get_text(item.url))
        return item

    def parse_detail(self, html: str) -> str:
        return ""

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        """Text used for disease recognition."""
        return item.title, item.full_text

    strict_country_hints = False

    def geo_match_inputs(self, item: RawItem) -> tuple[str, str, list[str]]:
        """Text and country hints used for geographical resolution."""
        return item.title, item.full_text, item.country_hints

    def accept(self, item: RawItem, disease_ids: list[str]) -> bool:
        """Should this item become alerts? Default: if a disease was found,
        or if the source keeps unmatched items (``keep_unmatched``)."""
        return bool(disease_ids) or self.keep_unmatched


_WS = re.compile(r"\s+")


def html_to_text(html: str | None) -> str:
    """Strip tags and collapse whitespace."""
    if not html:
        return ""
    text = BeautifulSoup(html, "lxml").get_text(" ")
    return _WS.sub(" ", text).strip()
