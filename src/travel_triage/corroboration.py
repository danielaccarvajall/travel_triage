"""Publisher-aware evidence summaries for candidate event clusters.

Multiple publishers do not imply independent epidemiological evidence.
"""

from dataclasses import dataclass

from travel_triage.alerts import OutbreakAlert
from travel_triage.event_clusters import EventCluster
from travel_triage.events import EventMatch, compare_reports
from travel_triage.evidence_roles import classify_evidence


@dataclass(frozen=True)
class EvidenceSummary:
    cluster_id: str
    country_code: str
    candidate_report_count: int
    contextual_report_count: int
    candidate_publishers: tuple[str, ...]
    contextual_publishers: tuple[str, ...]
    related_candidate_publishers: tuple[str, ...]
    all_publishers: tuple[str, ...]
    related_candidate_ids: tuple[int, ...]
    related_matches: tuple[EventMatch, ...]
    evidence_status: str
    independence_status: str
    requires_review: bool


def summarize_evidence(
    cluster: EventCluster,
    alerts: list[OutbreakAlert],
    *,
    max_days: int = 30,
    geography_mode: str = "tiered",
) -> EvidenceSummary:
    """Summarize publisher coverage without asserting confirmation."""

    member_ids = {report.alert_id for report in cluster.reports}

    candidate_publishers = {report.source for report in cluster.reports}

    contextual_publishers = {report.source for report in cluster.contextual_reports}

    related_reports = {}
    related_matches = {}

    for external in alerts:
        if external.alert_id in member_ids:
            continue

        if not classify_evidence(external).event_candidate:
            continue

        for member in cluster.reports:
            if external.source == member.source:
                continue

            match = compare_reports(
                member,
                external,
                max_days=max_days,
                geography_mode=geography_mode,
            )

            if not match.compatible:
                continue

            if match.association != "candidate_event":
                continue

            if not any(
                geo.country_code == cluster.country_code and geo.spatial_relation != "disjoint_regions"
                for geo in match.geography
            ):
                continue

            related_reports[external.alert_id] = external

            related_matches[(member.alert_id, external.alert_id)] = match

    related_publishers = {report.source for report in related_reports.values()}

    all_publishers = candidate_publishers | contextual_publishers | related_publishers

    if len(candidate_publishers) > 1:
        status = "multi_publisher_candidate_cluster"
    elif related_reports:
        status = "cross_publisher_candidate_association"
    elif len(all_publishers) > 1:
        status = "multi_publisher_context"
    else:
        status = "single_publisher"

    return EvidenceSummary(
        cluster_id=cluster.cluster_id,
        country_code=cluster.country_code,
        candidate_report_count=len(member_ids),
        contextual_report_count=len({report.alert_id for report in cluster.contextual_reports}),
        candidate_publishers=tuple(sorted(candidate_publishers)),
        contextual_publishers=tuple(sorted(contextual_publishers)),
        related_candidate_publishers=tuple(sorted(related_publishers)),
        all_publishers=tuple(sorted(all_publishers)),
        related_candidate_ids=tuple(sorted(related_reports)),
        related_matches=tuple(related_matches[key] for key in sorted(related_matches)),
        evidence_status=status,
        independence_status="not_established",
        requires_review=True,
    )
