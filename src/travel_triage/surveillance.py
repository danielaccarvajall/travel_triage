"""Export public outbreak report metadata from a filtered dashboard view."""

from __future__ import annotations

import csv
from io import StringIO

from .alerts import OutbreakAlert

_COLUMNS = (
    "report_id",
    "disease_id",
    "disease_name",
    "publisher_id",
    "publisher",
    "publisher_authority",
    "report_kind",
    "report_status",
    "source_alert_level",
    "report_title",
    "source_url",
    "published",
    "source_updated",
    "first_seen_by_collector",
    "last_seen_by_collector",
    "reported_end",
    "country_code",
    "country_name",
    "region",
    "city",
    "location_precision",
    "location_basis",
)


def _csv_cell(value):
    """Prevent scraped strings from becoming formulas when opened in a spreadsheet."""
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value
    return value


def reports_csv(reports: list[OutbreakAlert]) -> bytes:
    """One row per displayed report location. Rows for one report share a report ID."""
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(_COLUMNS)
    for report in reports:
        metadata = (
            report.alert_id,
            report.disease_id,
            report.disease_name,
            report.source,
            report.source_label,
            report.source_authority,
            report.alert_kind,
            report.status,
            report.severity,
            report.title,
            report.url,
            report.published,
            report.source_updated,
            report.first_seen,
            report.last_seen,
            report.ends,
        )
        for place in report.places:
            values = (
                *metadata,
                place.country_code,
                place.country_name,
                place.admin1,
                place.city,
                place.precision,
                place.basis,
            )
            writer.writerow(map(_csv_cell, values))
    return buffer.getvalue().encode("utf-8-sig")
