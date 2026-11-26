"""NaTHNaC TravelHealthPro outbreak surveillance connector."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import UTC, datetime

import feedparser

from outbreak_collector.connectors.base import Connector, html_to_text
from outbreak_collector.models import (
    AlertKind,
    AlertStatus,
    RawItem,
    SourceAuthority,
    SourceType,
)

log = logging.getLogger(__name__)

RSS_URL = "https://travelhealthpro.org.uk/rss-outbreaks.php"
OUTBREAK_URL = "https://travelhealthpro.org.uk/outbreaks"

TITLE_PATTERN = re.compile(
    r"^(?P<disease>.+?)\s+in\s+(?P<country>.+)$",
    re.IGNORECASE,
)

AMBIGUOUS_LOCATION = re.compile(
    r"[,;/]|\band\b|\bmultiple\b|\bglobal\b|"
    r"\bworldwide\b|\bunknown\b",
    re.IGNORECASE,
)


class NathnacConnector(Connector):
    """Collect travel-related disease reports from NaTHNaC."""

    name = "nathnac"
    label = "NaTHNaC TravelHealthPro"

    # The feed aggregates reports from multiple publishers.
    # Verification is not available in the sampled RSS entries.
    source_type = SourceType.SECONDARY
    source_authority = SourceAuthority.SECONDARY

    alert_kind = AlertKind.OUTBREAK_REPORT

    keep_unmatched = False
    listing_is_complete = False
    has_details = False
    strict_country_hints = True

    def fetch(self, http):
        return http.get(RSS_URL).content

    def parse(self, payload: bytes) -> list[RawItem]:
        feed = feedparser.parse(payload)

        if feed.bozo:
            raise ValueError(f"Invalid NaTHNaC RSS feed: {feed.bozo_exception}")

        if not feed.entries:
            raise ValueError("NaTHNaC RSS feed contains no entries")

        items = []
        seen = set()

        for entry in feed.entries:
            title = html_to_text(entry.get("title", "")).strip()
            summary = html_to_text(entry.get("summary", "")).strip()

            match = TITLE_PATTERN.fullmatch(title)

            if not match or not summary:
                log.warning(
                    "Skipping unsupported NaTHNaC entry: %s",
                    title,
                )
                continue

            disease = match.group("disease").strip()
            country = match.group("country").strip()

            if AMBIGUOUS_LOCATION.search(country):
                log.warning(
                    "Skipping ambiguous NaTHNaC location: %s",
                    country,
                )
                continue

            date = entry.get("published_parsed")

            if not date:
                log.warning(
                    "Missing NaTHNaC publication date: %s",
                    title,
                )
                continue

            published_at = datetime(*date[:6], tzinfo=UTC)

            # One report identity per disease, country and publication date.
            identity = "|".join(
                [
                    disease.casefold(),
                    country.casefold(),
                    published_at.date().isoformat(),
                ]
            )

            item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

            if item_id in seen:
                continue

            seen.add(item_id)

            items.append(
                RawItem(
                    source=self.name,
                    source_item_id=item_id,
                    title=title,
                    url=OUTBREAK_URL,
                    published_at=published_at,
                    text=summary,
                    country_hints=[country],
                    status=AlertStatus.UNKNOWN,
                    status_reason=(
                        "NaTHNaC surveillance report; "
                        "verification and current outbreak "
                        "activity not established from RSS"
                    ),
                    extra={
                        "disease": disease,
                        "country": country,
                        "verification_status": "unknown",
                        "original_source": None,
                        "feed_url": RSS_URL,
                    },
                )
            )

        if not items:
            raise ValueError("No supported NaTHNaC outbreak entries found")

        return items

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        return item.extra["disease"], ""

    def geo_match_inputs(self, item: RawItem) -> tuple[str, str, list[str]]:
        return "", "", item.country_hints
