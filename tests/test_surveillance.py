"""Filtered surveillance export is an explicitly public, location-level CSV."""

import csv
from io import StringIO

from app_helpers import ago, alert

from travel_triage.surveillance import reports_csv


def test_csv_repeats_report_id_for_each_location_and_preserves_provenance():
    report = alert("dengue", "BR", precision="admin1", admin1="São Paulo", alert_id=7)
    report.places.extend(alert("dengue", "TH").places)
    report.source_updated = ago(3)
    report.first_seen = ago(9)
    report.last_seen = ago(1)
    report.title = " =1+2"

    rows = list(csv.DictReader(StringIO(reports_csv([report]).decode("utf-8-sig"))))
    assert [(row["report_id"], row["country_code"]) for row in rows] == [("7", "BR"), ("7", "TH")]
    assert rows[0]["region"] == "São Paulo"
    assert rows[0]["source_updated"] == ago(3).isoformat()
    assert rows[0]["first_seen_by_collector"] == ago(9).isoformat()
    assert rows[0]["last_seen_by_collector"] == ago(1).isoformat()
    assert rows[0]["reported_end"] == ""
    assert rows[0]["report_title"] == "' =1+2"
