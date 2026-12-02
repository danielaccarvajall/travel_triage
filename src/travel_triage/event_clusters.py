"""Conservative country-specific candidate outbreak clustering."""

from dataclasses import dataclass
from hashlib import sha256

from outbreak_collector.enrich.pathogens import (
    identify_pathogen,
    refresh_pathogen_caches,
)
from travel_triage.alerts import OutbreakAlert
from travel_triage.event_geography import group_countries
from travel_triage.events import compare_reports
from travel_triage.evidence_roles import classify_evidence


@dataclass(frozen=True)
class EventCluster:
    cluster_id: str
    country_code: str
    pathogen_id: str
    reports: tuple[OutbreakAlert, ...]
    contextual_reports: tuple[OutbreakAlert, ...]
    requires_review: bool

    @property
    def publishers(self) -> tuple[str, ...]:
        return tuple(sorted({report.source for report in self.reports}))

    @property
    def all_publishers(self) -> tuple[str, ...]:
        return tuple(sorted({report.source for report in (self.reports + self.contextual_reports)}))


def cluster_reports(
    alerts: list[OutbreakAlert],
    *,
    max_days: int = 30,
    geography_mode: str = "strict",
) -> tuple[EventCluster, ...]:
    """Group mutually compatible reports without merging records."""

    refresh_pathogen_caches()

    if max_days < 0:
        raise ValueError("max_days must be non-negative")

    if geography_mode not in {"strict", "tiered"}:
        raise ValueError("Unsupported geography mode")

    groups: dict[tuple[str, str], list[OutbreakAlert]] = {}

    context = []

    for alert in alerts:
        role = classify_evidence(alert)

        if role.role in {
            "operational",
            "educational",
            "unclassified",
        }:
            continue

        if not role.event_candidate:
            context.append(alert)
            continue

        identity = identify_pathogen(
            alert.disease_id,
            alert.title,
        )

        if not identity.pathogen_id or not alert.published:
            continue

        for country, places in group_countries(alert).items():
            if geography_mode == "strict" and not any(p.location_basis == "stated_by_source" for p in places):
                continue

            key = (country, identity.pathogen_id)
            groups.setdefault(key, []).append(alert)

    def compatible_in_country(first, second, country):
        match = compare_reports(
            first,
            second,
            max_days=max_days,
            geography_mode=geography_mode,
        )

        return match.compatible and any(
            geo.country_code == country and geo.spatial_relation != "disjoint_regions"
            for geo in match.geography
        )

    clusters = []

    for (country, pathogen), reports in sorted(groups.items()):
        ordered = sorted(
            reports,
            key=lambda a: (a.published, a.alert_id),
        )

        partitions: list[list[OutbreakAlert]] = []

        for report in ordered:
            for partition in partitions:
                if all(compatible_in_country(report, existing, country) for existing in partition):
                    partition.append(report)
                    break
            else:
                partitions.append([report])

        for partition in partitions:
            supporting = {}

            for candidate in context:
                if any(compatible_in_country(candidate, report, country) for report in partition):
                    supporting[candidate.alert_id] = candidate

            members = tuple(partition)

            context_members = tuple(
                sorted(
                    supporting.values(),
                    key=lambda a: a.alert_id,
                )
            )

            signature = "|".join(
                [
                    country,
                    pathogen,
                    *sorted(str(a.alert_id) for a in members),
                ]
            )

            cluster_id = sha256(signature.encode()).hexdigest()[:16]

            clusters.append(
                EventCluster(
                    cluster_id=cluster_id,
                    country_code=country,
                    pathogen_id=pathogen,
                    reports=members,
                    contextual_reports=context_members,
                    requires_review=True,
                )
            )

    return tuple(clusters)
