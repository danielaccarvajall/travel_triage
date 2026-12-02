"""WHO Disease Outbreak News (DON), via the public OData JSON API.

* No API key. ``$orderby`` and ``$top`` are required, otherwise the API
  returns very old records in random order.
* The API has no readable country field, so the country comes from the title
  ("Middle East respiratory syndrome (MERS) – Qatar") and sub-national places
  from the text.
* We only use Title + Summary/Overview + Epidemiology for place extraction:
  the Assessment and Advice sections often mention *other* countries for
  context, which would create false locations.
"""

from __future__ import annotations

import re
from datetime import datetime

from ..models import AlertKind, RawItem, SourceAuthority, SourceType
from .base import Connector, html_to_text

API_URL = "https://www.who.int/api/news/diseaseoutbreaknews"
ITEM_URL = "https://www.who.int/emergencies/disease-outbreak-news/item/{url_name}"

# Title separators seen in practice: "Disease – Country", "Disease - Country",
# "Disease, Country A, Country B and Country C", "Disease- Country".
_TITLE_SPLIT = re.compile(r"\s*[–—-]\s+|\s+[–—-]\s*|,\s+(?=[A-Z])")


def countries_from_title(title: str) -> list[str]:
    """Return the place part of a DON title as a list of names.

    "Ebola disease caused by Bundibugyo virus, Democratic Republic of the Congo,
    Kenya and Nigeria" -> ["Democratic Republic of the Congo", "Kenya", "Nigeria"]
    """
    parts = _TITLE_SPLIT.split(title)
    if len(parts) < 2:
        return []
    places: list[str] = []
    for part in parts[1:]:
        for name in re.split(r",\s*|\s+and\s+", part):
            name = name.strip(" .")
            if name:
                places.append(name)
    return places


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class WhoDonConnector(Connector):
    name = "who_don"
    label = "WHO Disease Outbreak News"
    source_type = SourceType.OFFICIAL
    source_authority = SourceAuthority.OFFICIAL_AGENCY
    alert_kind = AlertKind.OUTBREAK_REPORT
    # A DON is a dated report of an event; WHO gives no "active/closed" status,
    # so status stays "unknown" (or "historical" once old, see pipeline).
    licence = "© WHO. Cite the source; no automated-use restriction found (checked 2026-11-24)."

    def __init__(self, max_items: int = 50):
        self.max_items = max_items

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        """Use the primary report title for disease attribution.

        WHO report bodies may mention unrelated diseases in background
        information, differential diagnoses and transmission comparisons.
        Retain the full text for geographical enrichment and provenance.
        """
        return item.title, ""

    def fetch(self, http):
        params = {
            "$orderby": "PublicationDateAndTime desc",
            "$top": str(self.max_items),
            "$select": "DonId,UrlName,Title,PublicationDateAndTime,LastModified,Summary,Overview,Epidemiology",
        }
        return http.get_json(API_URL, params=params)

    def parse(self, payload) -> list[RawItem]:
        items = []
        for rec in payload.get("value", []):
            title = (rec.get("Title") or "").strip()
            url_name = rec.get("UrlName") or rec.get("DonId")
            summary = html_to_text(rec.get("Summary")) or html_to_text(rec.get("Overview"))
            epi = html_to_text(rec.get("Epidemiology"))
            items.append(
                RawItem(
                    source=self.name,
                    source_item_id=rec.get("DonId") or url_name,
                    title=title,
                    url=ITEM_URL.format(url_name=url_name),
                    published_at=_parse_date(rec.get("PublicationDateAndTime")),
                    source_updated_at=_parse_date(rec.get("LastModified")),
                    text=f"{summary} {epi}".strip(),
                    country_hints=countries_from_title(title),
                )
            )
        return items
