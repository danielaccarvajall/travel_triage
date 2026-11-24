"""UK FCDO foreign travel advice, via the GOV.UK Content API.

* One request returns every country with its latest ``change_description``
  ("New information about Ebola screening...") and ``public_updated_at``.
* Licence: Open Government Licence v3, "anyone can use this API for any
  purpose", rate limit 10 requests/second (we make one request per run).
* This is travel *advice* from a foreign ministry, not an epidemiological
  report. Its alerts are labelled ``alert_kind = "travel_advice"`` and
  ``source_authority = "government_advisory"`` so the app can show them as
  complementary context, separate from WHO/CDC/ECDC outbreak reports.
* A disease name alone is not enough: "health risks you may face in Chad,
  including dengue" is generic advice, not news of an outbreak. We keep an
  update only if it names a disease from our table **and** uses outbreak
  language (outbreak, cases, screening, epidemic...). See ``accept``.
* Each change gets its own id (country + update time). The index only shows
  the latest change per country, so when a newer change appears the previous
  one is marked ``historical`` ("superseded"), never deleted.
"""

from __future__ import annotations

import re
from datetime import datetime

from ..models import AlertKind, AlertStatus, RawItem, SourceAuthority, SourceType
from .base import Connector

INDEX_URL = "https://www.gov.uk/api/content/foreign-travel-advice"


class FcdoConnector(Connector):
    name = "fcdo"
    label = "UK FCDO travel advice"
    source_type = SourceType.OFFICIAL
    source_authority = SourceAuthority.GOVERNMENT_ADVISORY
    alert_kind = AlertKind.TRAVEL_ADVICE
    licence = "Open Government Licence v3.0 – © Crown copyright."
    keep_unmatched = False
    listing_is_complete = True
    delisted_status = AlertStatus.HISTORICAL
    delisted_reason = "Superseded by a newer FCDO travel advice update for this country."

    OUTBREAK_CONTEXT = re.compile(
        r"\b(outbreaks?|epidemics?|cases?|screening|spread|transmission|confirmed|reported)\b", re.I
    )

    def accept(self, item: RawItem, disease_ids: list[str]) -> bool:
        return bool(disease_ids) and bool(self.OUTBREAK_CONTEXT.search(item.text))

    def fetch(self, http):
        return http.get_json(INDEX_URL)

    def parse(self, payload) -> list[RawItem]:
        items = []
        for child in payload.get("links", {}).get("children", []):
            details = child.get("details", {})
            change = (details.get("change_description") or "").strip()
            country = (details.get("country") or {}).get("name")
            updated = child.get("public_updated_at")
            if not change or not country:
                continue
            items.append(
                RawItem(
                    source=self.name,
                    source_item_id=f"{child.get('base_path')}@{updated}",
                    title=f"{child.get('title', country)}: {change}",
                    url=child.get("web_url") or f"https://www.gov.uk{child.get('base_path', '')}",
                    published_at=datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None,
                    text=change,
                    country_hints=[country],
                    source_updated_at=datetime.fromisoformat(updated.replace("Z", "+00:00"))
                    if updated
                    else None,
                    status=AlertStatus.ACTIVE,
                    status_reason="Latest FCDO travel advice update for this country.",
                )
            )
        return items
