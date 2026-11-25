"""Reading alerts from the collector's flat view, old and new schema."""

from __future__ import annotations

from travel_triage.alerts import group_rows

BASE = dict(
    alert_id=1,
    source="cdc_notices",
    source_type="official",
    disease_id="dengue",
    disease_name="Dengue",
    title="Global Dengue",
    url="https://example.org",
    published_at="2026-11-10 00:00:00",
    country_code="BD",
    country_name="Bangladesh",
    admin1=None,
    city=None,
    lat=23.7,
    lon=90.4,
    precision="country",
    method="source_field",
)


def test_old_schema_is_derived():
    a = group_rows([{**BASE, "confidence": "high", "severity": "Level 1"}])[0]
    assert a.severity == "Level 1"
    assert a.source_authority == "official_agency" and a.alert_kind == "travel_notice"
    assert "not infection risk" in a.level_scale
    assert a.status == "unknown"
    assert a.places[0].basis == "country_source"


def test_new_schema_fields_are_read():
    row = {
        **BASE,
        "alert_level": "Level 2",
        "alert_level_scale": "scale text",
        "source_authority": "official_agency",
        "alert_kind": "travel_notice",
        "status": "closed",
        "ends_at": "2026-11-20 00:00:00",
        "last_seen_at": "2026-11-24 12:00:00",
        "listed_by_source": False,
        "location_basis": "found_in_text",
        "precision": "admin1",
    }
    a = group_rows([row])[0]
    assert a.severity == "Level 2" and a.level_scale == "scale text"
    assert a.status == "closed" and str(a.ends) == "2026-11-20" and a.listed_by_source is False
    assert a.confidence == "high"  # derived from source_type when the column is gone
    assert a.places[0].basis == "region_text" and a.places[0].coords_approximate


def test_fcdo_is_government_advice():
    a = group_rows([{**BASE, "source": "fcdo"}])[0]
    assert a.source_authority == "government_advisory" and a.is_advice


def test_source_freshness_follows_its_age():
    from datetime import UTC, datetime, timedelta

    from travel_triage.alerts import SourceStatus

    now = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)

    def status(hours, ok=True):
        last = None if hours is None else now - timedelta(hours=hours)
        return SourceStatus("who_don", last, "ok" if ok else "error", None)

    assert status(3).freshness(now) == "fresh"
    assert status(14).freshness(now) == "late"  # "ok", but runs were missed
    assert status(30).freshness(now) == "stale"
    assert status(None).freshness(now) == "never"
    assert status(2, ok=False).freshness(now) == "error"
