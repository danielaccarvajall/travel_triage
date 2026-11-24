"""CDC Travel Health Notices, parsed from the HTML list page.

* The RSS feed stopped updating in January 2026, so we read the HTML page,
  which is current. One request per run.
* CDC's robots.txt asks every crawler for ``Crawl-delay: 20``; the shared HTTP
  client honours it automatically.
* Each notice has a level (1 = usual precautions ... 4 = avoid all travel),
  which we keep as ``alert_level``. It is a travel *advisory* level, not a
  probability of infection, so the app must not read it as patient risk.
* Multi-country notices ("Global Dengue") hide their country list in a hidden
  search panel; we read it so each country gets its own location.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import AlertKind, AlertStatus, RawItem, SourceAuthority, SourceType
from .base import Connector

LIST_URL = "https://wwwnc.cdc.gov/travel/notices/"

_IN_COUNTRY = re.compile(r"\bin\s+(?:the\s+)?(.+)$")


def _parse_date(text: str) -> datetime | None:
    try:
        return datetime.strptime(text.strip(), "%B %d, %Y").replace(tzinfo=UTC)
    except ValueError:
        return None


def _country_list(search_text: str, title: str) -> list[str]:
    """Extract the last "Country List : A, B, C" block from the hidden panel."""
    if "Country List" not in search_text:
        return []
    block = search_text.rsplit("Country List", 1)[1].lstrip(" :")
    # The panel ends with "<title><numeric id>"; cut it off.
    idx = block.rfind(title)
    if idx > 0:
        block = block[:idx]
    names = []
    for name in block.split(","):
        name = name.strip()
        if name and not name.lower().startswith("including"):
            names.append(name)
    return names


class CdcNoticesConnector(Connector):
    name = "cdc_notices"
    label = "CDC Travel Health Notices"
    source_type = SourceType.OFFICIAL
    source_authority = SourceAuthority.OFFICIAL_AGENCY
    alert_kind = AlertKind.TRAVEL_NOTICE
    alert_level_scale = (
        "CDC travel health notice level 1-4 (1 usual precautions, 2 enhanced precautions, "
        "3 reconsider nonessential travel, 4 avoid all travel). A travel advisory level, "
        "not the probability that a traveller is infected."
    )
    # The page lists every current notice, so absence is informative, but CDC
    # does not say why a notice was removed: we mark it "unknown", never delete it.
    listing_is_complete = True
    delisted_reason = (
        "No longer listed on the CDC Travel Health Notices page; CDC does not state an end date."
    )
    licence = "US Government work, generally public domain. Cite CDC; do not use the logo."
    # Detail pages name provinces and cities ("Panama City", "Merca Panamá").
    # robots.txt asks for 20 s between requests, so this is slow only on the first run.
    has_details = True

    def fetch(self, http):
        return http.get_text(LIST_URL)

    def parse(self, payload: str) -> list[RawItem]:
        soup = BeautifulSoup(payload, "lxml")
        items: list[RawItem] = []
        for level in range(4, 0, -1):
            block = soup.find(id=f"level{level}")
            if block is None:
                continue
            for li in block.select("ul.list-block > li"):
                link = li.select_one("a.readmore") or li.find("a", href=re.compile(r"/travel/notices/"))
                if link is None:
                    continue
                href = urljoin(LIST_URL, link["href"])
                title_a = li.find("a", href=link["href"], class_=False) or link
                title = title_a.get_text(" ", strip=True)
                date_el = li.select_one("span.date")
                summary_el = li.select_one("span.summary")
                panel = li.select_one("#SearchPanel")
                summary = summary_el.get_text(" ", strip=True) if summary_el else ""

                hints = _country_list(panel.get_text(" ", strip=True), title) if panel else []
                if not hints:
                    m = _IN_COUNTRY.search(title)
                    if m:
                        hints = [m.group(1)]

                badge = li.select_one("span.badge")
                badge_text = badge.get_text(strip=True) if badge else None
                listed_date = _parse_date(date_el.get_text()) if date_el else None
                items.append(
                    RawItem(
                        source=self.name,
                        source_item_id=href,
                        title=title,
                        url=href,
                        # CDC shows one date per notice. With an "Updated" badge it is
                        # the date of the update, so we store it as such.
                        published_at=listed_date,
                        source_updated_at=listed_date if badge_text == "Updated" else None,
                        text=summary,
                        country_hints=hints,
                        alert_level=f"Level {level}",
                        status=AlertStatus.ACTIVE,
                        status_reason="Listed as a current notice on the CDC Travel Health Notices page.",
                        extra={"badge": badge_text},
                    )
                )
        return items

    def parse_detail(self, html: str) -> str:
        soup = BeautifulSoup(html, "lxml")
        area = soup.select_one("#contentArea")
        if area is None:
            return ""
        text = area.get_text(" ", strip=True)
        # Keep the "Key points" / situation text; drop the level legend at the
        # top and the long list of links at the bottom.
        if "Key points" in text:
            text = text.split("Key points", 1)[1]
        for marker in ("Traveler Information", "Clinician Information"):
            text = text.split(marker, 1)[0]
        return text.strip()
