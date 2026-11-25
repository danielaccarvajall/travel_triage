"""UKHSA weekly global outbreak surveillance via GOV.UK Content API."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

from bs4 import BeautifulSoup

from ..models import (
    AlertKind,
    AlertStatus,
    RawItem,
    SourceAuthority,
    SourceType,
)
from .base import Connector

BASE_URL = "https://www.gov.uk"

COLLECTION_URL = BASE_URL + "/api/content/government/collections/outbreaks-under-monitoring"

ANNUAL_PATTERN = re.compile(
    r"^Outbreaks under monitoring in (\d{4})$",
    re.I,
)

WEEKLY_PATTERN = re.compile(
    r"week ending (\d{1,2} [A-Za-z]+ \d{4})",
    re.I,
)

REQUIRED_FIELDS = {
    "disease or pathogen",
    "location",
    "status",
    "reporting date",
    "summary",
}


def parse_datetime(value):
    if not value:
        return None

    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def weekly_date(title):
    match = WEEKLY_PATTERN.search(title or "")

    if not match:
        return None

    return datetime.strptime(match.group(1), "%d %B %Y").replace(tzinfo=UTC)


def normalise(value):
    return " ".join(value.split()).strip()


def is_ambiguous_location(location):
    value = location.casefold()

    return (
        not value
        or value
        in {
            "multi-country",
            "multiple countries",
            "global",
            "worldwide",
            "unknown",
            "not specified",
        }
        or any(separator in value for separator in [",", ";", "/", " and "])
    )


class UkhsaConnector(Connector):
    name = "ukhsa"
    label = "UKHSA global outbreak surveillance"

    source_type = SourceType.OFFICIAL
    source_authority = SourceAuthority.OFFICIAL_AGENCY
    alert_kind = AlertKind.OUTBREAK_REPORT

    licence = "Open Government Licence where applicable; subject to individual publication terms."

    keep_unmatched = False
    listing_is_complete = False
    has_details = False

    def __init__(self, backfill_weeks=12):
        if backfill_weeks < 1:
            raise ValueError("backfill_weeks must be positive")

        self.backfill_weeks = backfill_weeks

    def fetch(self, http):
        collection = http.get_json(COLLECTION_URL)

        annual_documents = []

        for doc in collection.get("links", {}).get("documents", []):
            match = ANNUAL_PATTERN.fullmatch(doc.get("title", ""))

            if match and doc.get("api_url") and not doc.get("withdrawn", False):
                annual_documents.append((int(match.group(1)), doc))

        if not annual_documents:
            raise ValueError("No UKHSA annual publications found")

        annual_documents.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        weekly_documents = {}
        now = datetime.now(UTC)

        # Include the previous annual publication
        # when necessary, e.g. around January.
        for _, annual in annual_documents:
            payload = http.get_json(annual["api_url"])

            # Inspect direct linked documents without
            # depending on a specific link-group name.
            for group in payload.get("links", {}).values():
                if not isinstance(group, list):
                    continue

                for doc in group:
                    if doc.get("withdrawn", False):
                        continue

                    if doc.get("document_type") != "html_publication":
                        continue

                    title = doc.get("title", "")
                    report_date = weekly_date(title)
                    api_url = doc.get("api_url")

                    if (
                        report_date is None
                        or report_date > now
                        or not api_url
                        or not title.lower().startswith("outbreaks under monitoring")
                    ):
                        continue

                    weekly_documents[api_url] = (
                        report_date,
                        doc,
                    )

            if len(weekly_documents) >= self.backfill_weeks:
                break

        if not weekly_documents:
            raise ValueError("No UKHSA weekly publications found")

        ordered = sorted(
            weekly_documents.values(),
            key=lambda item: item[0],
            reverse=True,
        )

        reports = []

        for _, doc in ordered[: self.backfill_weeks]:
            reports.append(http.get_json(doc["api_url"]))

        return reports

    def parse(self, payload) -> list[RawItem]:
        items = []

        for report in payload:
            if report.get("withdrawn", False):
                continue

            body = report.get("details", {}).get("body")

            if not isinstance(body, str) or not body:
                raise ValueError("Missing UKHSA weekly report body")

            report_id = report.get("content_id")
            report_url = report.get("web_url")

            if not report_url:
                base_path = report.get("base_path")

                if base_path and base_path.startswith("/"):
                    report_url = BASE_URL + base_path

            if not report_id or not report_url:
                raise ValueError("Missing UKHSA report identifier or URL")

            published = parse_datetime(report.get("first_published_at"))

            updated = parse_datetime(report.get("public_updated_at"))

            soup = BeautifulSoup(body, "html.parser")

            recognised_tables = 0
            seen_ids = set()

            for table in soup.find_all("table"):
                fields = {}

                for row in table.find_all("tr"):
                    cells = row.find_all(
                        ["th", "td"],
                        recursive=False,
                    )

                    if len(cells) != 2:
                        continue

                    key = normalise(cells[0].get_text(" ", strip=True)).casefold()

                    value = normalise(cells[1].get_text(" ", strip=True))

                    fields[key] = value

                if not REQUIRED_FIELDS.issubset(fields):
                    continue

                recognised_tables += 1

                disease = fields["disease or pathogen"]
                location = fields["location"]
                source_status = fields["status"]
                reporting_date = fields["reporting date"]
                summary = fields["summary"]

                if not disease or not location or not summary:
                    raise ValueError("Incomplete UKHSA event table")

                ambiguous = is_ambiguous_location(location)

                # "New" and "Update" describe the
                # publication, not outbreak activity.
                status = AlertStatus.UNKNOWN

                identity = f"{report_id}|{disease.casefold()}|{location.casefold()}"

                event_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

                if event_id in seen_ids:
                    raise ValueError("Ambiguous UKHSA event identity")

                seen_ids.add(event_id)

                items.append(
                    RawItem(
                        source=self.name,
                        source_item_id=event_id,
                        title=f"{disease} — {location}",
                        url=report_url,
                        published_at=published,
                        source_updated_at=updated,
                        text=(
                            f"{disease}. Location: {location}. Reporting date: {reporting_date}. {summary}"
                        ),
                        country_hints=([] if ambiguous else [location]),
                        status=status,
                        status_reason=(
                            f"UKHSA report status: {source_status}. Current outbreak activity not inferred."
                        ),
                        extra={
                            "report_id": report_id,
                            "report_title": report.get("title"),
                            "disease": disease,
                            "location": location,
                            "reporting_date": reporting_date,
                            "source_status": source_status,
                            "summary": summary,
                            "requires_geo_review": ambiguous,
                        },
                    )
                )

            if recognised_tables == 0:
                raise ValueError(f"No recognised UKHSA event tables: {report_url}")

        return items

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        """Use only the explicitly stated disease."""
        return item.extra["disease"], ""

    strict_country_hints = True

    def geo_match_inputs(self, item: RawItem) -> tuple[str, str, list[str]]:
        """Use structured location fields, not narrative geography."""
        return "", "", item.country_hints

    def accept(self, item, disease_ids):
        return bool(disease_ids) and not item.extra.get("requires_geo_review", True)
