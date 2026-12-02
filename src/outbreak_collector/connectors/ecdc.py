"""ECDC (European Centre for Disease Prevention and Control).

Two inputs, both under CC BY 4.0 (reuse allowed with attribution):

1. The *public health events* list page, updated daily. It replaced the weekly
   CDTR PDF (discontinued October 2026) and has the best sub-national detail.
2. A few topic RSS feeds (epidemiological updates, risk assessments, avian
   influenza, mpox, West Nile) for longer reports.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import feedparser
from bs4 import BeautifulSoup

from ..models import AlertKind, AlertStatus, RawItem, SourceAuthority, SourceType
from .base import Connector, html_to_text

log = logging.getLogger(__name__)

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
    source_authority = SourceAuthority.OFFICIAL_AGENCY
    alert_kind = AlertKind.OUTBREAK_REPORT
    alert_level_scale = (
        "ECDC event category: 'Outbreaks' (specific outbreak followed by ECDC) or "
        "'Periodic monitoring' (routine surveillance report). Not a risk level."
    )
    licence = "CC BY 4.0 – © ECDC. Attribution required; indicate changes."
    has_details = True

    def __init__(self, event_pages: int = 4):
        self.event_pages = event_pages

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        """Prevent operational announcements from becoming disease alerts."""
        if item.title.strip().casefold() == "expert deployment":
            return "", ""

        return super().disease_match_inputs(item)

    def fetch(self, http):
        # Each page/feed is fetched independently: if ECDC throttles one of
        # them, we keep the others instead of losing the whole source. Only if
        # nothing at all could be read does the source count as failed.
        pages, feeds, errors = [], {}, []
        for p in range(self.event_pages):
            try:
                pages.append(http.get_text(EVENTS_URL, params={"page": p} if p else None))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"events page {p}: {exc}")
        for term in FEED_TERMS:
            try:
                feeds[term] = http.get_text(FEED_URL.format(term=term))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"feed {term}: {exc}")
        if not pages and not feeds:
            raise RuntimeError("; ".join(errors))
        for e in errors:
            log.warning("ECDC partial fetch: %s", e)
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
            updated = datetime.fromisoformat(time_el["datetime"].replace("Z", "+00:00")) if time_el else None
            # Links look like /en/public-health-events/2026-evd-00017/2026-11-20:
            # an event code followed by the date of this update. The event code is
            # the stable id, so a new weekly update *updates* the alert instead of
            # creating a duplicate.
            event_path = re.sub(r"/\d{4}-\d{2}-\d{2}/?$", "", link["href"])
            status, reason = None, None
            if "Active" in badges:
                status, reason = AlertStatus.ACTIVE, "Marked 'Active' on the ECDC public health events page."
            elif "Not active" in badges:
                status, reason = (
                    AlertStatus.CLOSED,
                    "Marked 'Not active' on the ECDC public health events page.",
                )
            category = next((b for b in badges if b in ("Outbreaks", "Periodic monitoring")), None)
            out.append(
                RawItem(
                    source=self.name,
                    source_item_id=urljoin(BASE, event_path),
                    title=link.get_text(" ", strip=True),
                    url=url,
                    # The list only shows the date of the latest update.
                    published_at=updated,
                    source_updated_at=updated,
                    text=desc.get_text(" ", strip=True) if desc else "",
                    alert_level=category,
                    status=status,
                    status_reason=reason,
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
        texts = list(
            dict.fromkeys(  # exact duplicates out, order kept
                t for t in (el.get_text(" ", strip=True) for el in soup.select(".wysiwyg-content")) if t
            )
        )
        # The page repeats the summary inside the longer text; keep the longer one.
        return " ".join(t for t in texts if not any(t != o and t in o for o in texts))
