"""Conservative pairwise outbreak event matching.

Associations are hypotheses, not confirmed outbreak identities.
Original surveillance records remain unchanged.
"""

from dataclasses import dataclass

from outbreak_collector.enrich.pathogens import (
    identify_pathogen,
    pathogen_compatible,
)
from travel_triage.alerts import OutbreakAlert
from travel_triage.event_geography import (
    GeographicMatch,
    compare_geography,
)
from travel_triage.evidence_roles import classify_evidence


@dataclass(frozen=True)
class EventMatch:
    first_id: int
    second_id: int
    compatible: bool
    country_codes: tuple[str, ...]
    day_gap: int | None
    association: str
    reason: str
    geography: tuple[GeographicMatch, ...] = ()
    requires_review: bool = False


def compare_reports(
    first: OutbreakAlert,
    second: OutbreakAlert,
    *,
    max_days: int = 30,
    geography_mode: str = "strict",
) -> EventMatch:
    """Compare reports without asserting outbreak identity."""

    if max_days < 0:
        raise ValueError("max_days must be non-negative")

    if geography_mode not in {"strict", "tiered"}:
        raise ValueError("Unsupported geography mode")

    countries: tuple[str, ...] = ()
    geography: tuple[GeographicMatch, ...] = ()
    day_gap = None
    requires_review = False

    def result(compatible, association, reason):
        return EventMatch(
            first_id=first.alert_id,
            second_id=second.alert_id,
            compatible=compatible,
            country_codes=countries,
            day_gap=day_gap,
            association=association,
            reason=reason,
            geography=geography,
            requires_review=requires_review,
        )

    if first.alert_id == second.alert_id:
        return result(False, "rejected", "Same alert.")

    first_role = classify_evidence(first)
    second_role = classify_evidence(second)

    excluded_roles = {
        "operational",
        "educational",
        "unclassified",
    }

    if first_role.role in excluded_roles or second_role.role in excluded_roles:
        return result(
            False,
            "rejected",
            "Ineligible document role.",
        )

    if not (first_role.event_candidate or second_role.event_candidate):
        return result(
            False,
            "rejected",
            "Neither report can establish a candidate event.",
        )

    p1 = identify_pathogen(first.disease_id, first.title)
    p2 = identify_pathogen(second.disease_id, second.title)

    if not pathogen_compatible(p1, p2):
        return result(
            False,
            "rejected",
            "Incompatible or unresolved pathogen identity.",
        )

    geography = compare_geography(first, second)

    if geography_mode == "strict":
        geography = tuple(match for match in geography if match.tier == "G1")

    countries = tuple(match.country_code for match in geography)

    if not countries:
        reason = (
            "No shared source-attributed country." if geography_mode == "strict" else "No shared country."
        )

        return result(False, "rejected", reason)

    if not first.published or not second.published:
        return result(
            False,
            "rejected",
            "Missing publication date.",
        )

    day_gap = abs((first.published - second.published).days)

    if day_gap > max_days:
        return result(
            False,
            "rejected",
            "Publication gap exceeds matching window.",
        )

    requires_review = any(
        match.tier != "G1" or match.spatial_relation == "disjoint_regions" for match in geography
    )

    if first_role.event_candidate and second_role.event_candidate:
        association = "candidate_event"
    else:
        association = "contextual_support"

    return result(
        True,
        association,
        "Compatible pathogen, country and publication window.",
    )
