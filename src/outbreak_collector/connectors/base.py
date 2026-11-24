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
from ..models import RawItem, SourceType


class Connector(ABC):
    #: short machine name, also stored in the database
    name: str
    #: human readable name for the dashboard
    label: str
    source_type: SourceType = SourceType.OFFICIAL
    #: licence / terms summary, shown next to the data
    licence: str = ""
    #: keep items where no disease from our table was recognised?
    keep_unmatched: bool = True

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


_WS = re.compile(r"\s+")


def html_to_text(html: str | None) -> str:
    """Strip tags and collapse whitespace."""
    if not html:
        return ""
    text = BeautifulSoup(html, "lxml").get_text(" ")
    return _WS.sub(" ", text).strip()
