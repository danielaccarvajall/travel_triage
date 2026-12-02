"""The patient record the clinician enters.

Only plain data, no logic. It is built in the browser session and passed to the
risk engine; it is never written to disk or sent anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from .fhir import GpRecord


class StopKind(str, Enum):
    STAY = "stay"  # the patient stayed there (nights, or left the airport)
    TRANSIT = "transit"  # stopover / connecting flight


@dataclass
class Stop:
    """One place on the route. Order in ``Patient.route`` is travel order."""

    country_code: str  # ISO 3166-1 alpha-2
    place: str = ""  # city or region as typed; "" = whole country
    kind: StopKind = StopKind.STAY
    arrived: date | None = None
    left: date | None = None
    left_airport: bool | None = None  # transits only: None = not asked yet
    # Filled in by places.locate(); not entered by the clinician.
    lat: float | None = None
    lon: float | None = None
    place_found: bool = False
    elevation_m: int | None = None  # of the town found (GeoNames), for the altitude rule
    place_matched: str = ""  # the gazetteer name the typed place was read as

    @property
    def is_airside_transit(self) -> bool:
        """A transit where the patient did not (or may not have) left the airport."""
        return self.kind == StopKind.TRANSIT and self.left_airport is not True

    @property
    def has_dates(self) -> bool:
        return self.arrived is not None and self.left is not None


@dataclass
class Patient:
    age: int | None = None
    sex: str = "unknown"  # "female", "male", "unknown"
    pregnant: bool | None = None  # None = not asked / not applicable
    medical_history: str = ""
    symptoms: list[str] = field(default_factory=list)  # ids from risk_rules.toml [symptoms]
    other_symptoms: str = ""
    onset: date | None = None
    route: list[Stop] = field(default_factory=list)
    transits_asked: bool = False  # clinician confirmed they asked about stopovers
    vaccines: list[str] = field(default_factory=list)  # ids from [vaccines]
    vaccines_asked: bool = False
    malaria_prophylaxis: str = "unknown"  # "yes", "no", "unknown"
    exposures: list[str] = field(default_factory=list)  # ids from [exposures]
    exposures_asked: bool = False
    seen_on: date = field(default_factory=date.today)  # date of the assessment
    # The linked GP record (synthetic FHIR, data/fhir); None when no record is linked.
    record: GpRecord | None = None
    # What the clinician added from the free-text boxes (freetext.Finding), so
    # it can be listed as such in the summary, the note and the audit trail.
    free_text: list = field(default_factory=list)
