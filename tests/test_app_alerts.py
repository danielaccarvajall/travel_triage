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
