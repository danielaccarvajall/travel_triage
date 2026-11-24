"""Helpers shared by the clinician-app tests: synthetic alerts, no database."""

from __future__ import annotations

from datetime import date, timedelta

from travel_triage.alerts import AlertPlace, OutbreakAlert
from travel_triage.patient import Patient, Stop, StopKind

TODAY = date(2026, 11, 24)


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def alert(
    disease_id: str,
    country: str,
    published_days_ago: int = 10,
    source: str = "who_don",
    confidence: str = "high",
    precision: str = "country",
    lat=None,
    lon=None,
    admin1=None,
    city=None,
    alert_id: int = 1,
) -> OutbreakAlert:
    return OutbreakAlert(
        alert_id=alert_id,
        source=source,
        source_type="official",
        confidence=confidence,
        disease_id=disease_id,
        disease_name=disease_id,
        severity=None,
        title=f"{disease_id} in {country}",
        url="https://example.org",
        published=ago(published_days_ago),
        places=[AlertPlace(country, country, admin1, city, lat, lon, precision)],
    )


def stop(
    country: str,
    arrived: int | None,
    left: int | None,
    place: str = "",
    kind=StopKind.STAY,
    left_airport=None,
    lat=None,
    lon=None,
) -> Stop:
    return Stop(
        country,
        place,
        kind,
        ago(arrived) if arrived is not None else None,
        ago(left) if left is not None else None,
        left_airport,
        lat,
        lon,
        place_found=lat is not None,
    )


def patient(route, symptoms=("fever",), onset_days_ago: int | None = 3, **kw) -> Patient:
    defaults = dict(transits_asked=True, vaccines_asked=True, exposures_asked=True, malaria_prophylaxis="no")
    defaults.update(kw)
    return Patient(
        age=40,
        sex="male",
        symptoms=list(symptoms),
        onset=ago(onset_days_ago) if onset_days_ago is not None else None,
        route=list(route),
        seen_on=TODAY,
        **defaults,
    )
