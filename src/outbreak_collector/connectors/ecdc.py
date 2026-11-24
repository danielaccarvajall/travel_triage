"""ECDC (European Centre for Disease Prevention and Control).

Two inputs, both under CC BY 4.0 (reuse allowed with attribution):

1. The *public health events* list page, updated daily. It replaced the weekly
   CDTR PDF (discontinued October 2026) and has the best sub-national detail.
2. A few topic RSS feeds (epidemiological updates, risk assessments, avian
   influenza, mpox, West Nile) for longer reports.
"""

from __future__ import annotations

from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import feedparser
from bs4 import BeautifulSoup

from ..models import RawItem, SourceType
from .base import Connector, html_to_text

BASE = "https://www.ecdc.europa.eu"
EVENTS_URL = f"{BASE}/en/public-health-events"
FEED_URL = f"{BASE}/en/taxonomy/term/{{term}}/feed"

# Topic feeds relevant to outbreaks (the general "News" feed is left out on purpose).
FEED_TERMS = {
    1310: "Epidemiological updates",
    1295: "Risk assessments",
    323: "Avian influenza",
    2794: "Mpox",
    197: "West Nile virus",
}


class EcdcConnector(Connector):
    name = "ecdc"
    label = "ECDC"
    source_type = SourceType.OFFICIAL
    licence = "CC BY 4.0 – © ECDC. Attribution required; indicate changes."
    has_details = True

    def __init__(self, event_pages: int = 4):
        self.event_pages = event_pages

    def fetch(self, http):
        pages = [
            http.get_text(EVENTS_URL, params={"page": p} if p else None)
            for p in range(self.event_pages)
        ]
        feeds = {term: http.get_text(FEED_URL.format(term=term)) for term in FEED_TERMS}
        return {"event_pages": pages, "feeds": feeds}

    # -- parsing ---------------------------------------------------------
    def parse(self, payload) -> list[RawItem]:
        items: dict[str, RawItem] = {}
        for html in payload.get("event_pages", []):
            for item in self.parse_events_page(html):
                items.setdefault(item.source_item_id, item)
        for term, xml in payload.get("feeds", {}).items():
            for item in self.parse_feed(xml, term):
                items.setdefault(item.source_item_id, item)
        return list(items.values())

    def parse_events_page(self, html: str) -> list[RawItem]:
        soup = BeautifulSoup(html, "lxml")
        out = []
        for card in soup.select("div.ecdc-card"):
            link = card.select_one(".ecdc-card__title a")
            if link is None:
                continue
            url = urljoin(BASE, link["href"])
            time_el = card.select_one("time[datetime]")
            desc = card.select_one(".ecdc-card__description")
            badges = [b.get_text(strip=True) for b in card.select(".badge")]
            published = (
                datetime.fromisoformat(time_el["datetime"].replace("Z", "+00:00")) if time_el else None
            )
            out.append(
                RawItem(
                    source=self.name,
                    source_item_id=url,
                    title=link.get_text(" ", strip=True),
                    url=url,
                    published_at=published,
                    text=desc.get_text(" ", strip=True) if desc else "",
                    extra={"kind": "event", "badges": badges},
                )
            )
        return out

    def parse_feed(self, xml: str, term: int) -> list[RawItem]:
        feed = feedparser.parse(xml)
        out = []
        for entry in feed.entries:
            # The weekly "Communicable disease threats report" is a digest of
            # many unrelated events; the events page already lists each of them
            # separately, so the digest would only add duplicates without places.
            if "communicable disease threats report" in entry.title.lower():
                continue
            published = None
            if entry.get("published"):
                try:
                    published = parsedate_to_datetime(entry.published)
                except (TypeError, ValueError):
                    published = None
            out.append(
                RawItem(
                    source=self.name,
                    source_item_id=entry.link,
                    title=entry.title,
                    url=entry.link,
                    published_at=published,
                    text=html_to_text(entry.get("summary")),
                    extra={"kind": "feed", "feed": FEED_TERMS.get(term, str(term))},
                )
            )
        return out

    def parse_detail(self, html: str) -> str:
        soup = BeautifulSoup(html, "lxml")
        texts = list(dict.fromkeys(  # exact duplicates out, order kept
            t for t in (el.get_text(" ", strip=True) for el in soup.select(".wysiwyg-content")) if t
        ))
        # The page repeats the summary inside the longer text; keep the longer one.
        return " ".join(t for t in texts if not any(t != o and t in o for o in texts))
