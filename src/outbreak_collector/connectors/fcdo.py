"""UK FCDO foreign travel advice, via the GOV.UK Content API.

* One request returns every country with its latest ``change_description``
  ("New information about Ebola screening...") and ``public_updated_at``.
* Licence: Open Government Licence v3, "anyone can use this API for any
  purpose", rate limit 10 requests/second (we make one request per run).
* This is a travel *advisory* layer, not an outbreak feed. We only keep a
  country update when its change description names a disease from our table
  (``keep_unmatched = False``), so routine changes (passports, elections)
  do not become health alerts.
* Each change gets its own id (country + update time), so a new update for the
  same country creates a new alert instead of overwriting the old one.
"""

from __future__ import annotations

from datetime import datetime

from ..models import RawItem, SourceType
from .base import Connector

INDEX_URL = "https://www.gov.uk/api/content/foreign-travel-advice"


class FcdoConnector(Connector):
    name = "fcdo"
    label = "UK FCDO travel advice"
    source_type = SourceType.OFFICIAL
    licence = "Open Government Licence v3.0 – © Crown copyright."
    keep_unmatched = False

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
                )
            )
        return items
