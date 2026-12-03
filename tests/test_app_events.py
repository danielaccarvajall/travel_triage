"""Regression tests for geographical event associations."""

from datetime import date, timedelta

import pytest

from travel_triage.alerts import AlertPlace, OutbreakAlert
from travel_triage.event_geography import compare_geography
from travel_triage.events import compare_reports


def place(
    country="US",
    region=None,
    city=None,
    basis="stated_by_source",
):
    return AlertPlace(
        country_code=country,
        country_name=country,
        admin1=region,
        city=city,
        lat=None,
        lon=None,
        precision=("city" if city else "admin1" if region else "country"),
        method=("source_field" if basis == "stated_by_source" else "ner"),
        location_basis=basis,
    )


def report(
    alert_id,
    locations,
    *,
    title="Influenza A(H5N1)",
    disease="h5n1",
    source="who_don",
    gap=0,
    kind="outbreak_report",
):
    return OutbreakAlert(
        alert_id=alert_id,
        source=source,
        source_type="official",
        confidence="high",
        disease_id=disease,
        disease_name=disease,
        severity=None,
        title=title,
        url=f"https://example.org/{alert_id}",
        published=date(2026, 11, 24) - timedelta(days=gap),
        places=locations,
        alert_kind=kind,
    )


@pytest.mark.parametrize(
    ("basis_a", "basis_b", "expected"),
    [
        ("stated_by_source", "stated_by_source", "G1"),
        ("stated_by_source", "found_in_text", "G2"),
        ("found_in_text", "stated_by_source", "G2"),
        ("found_in_text", "found_in_text", "G3"),
    ],
)
def test_geographic_tiers(basis_a, basis_b, expected):
    first = report(1, [place(basis=basis_a)])
    second = report(2, [place(basis=basis_b)])

    matches = compare_geography(first, second)

    assert len(matches) == 1
    assert matches[0].tier == expected


def test_city_match():
    first = report(1, [place(region="Washington", city="Yakima")])
    second = report(2, [place(region="Washington", city="Yakima")])

    assert compare_geography(first, second)[0].spatial_relation == "city_match"


def test_region_normalization():
    first = report(1, [place("CD", "Haut-Uélé")])
    second = report(2, [place("CD", "Haut-Uele")])

    assert compare_geography(first, second)[0].spatial_relation == "region_match"


def test_disjoint_regions_require_review():
    first = report(1, [place(region="Washington")])
    second = report(2, [place(region="Texas")])

    match = compare_reports(first, second, geography_mode="tiered")

    assert match.compatible
    assert match.requires_review
    assert match.geography[0].spatial_relation == "disjoint_regions"


def test_country_only():
    first = report(1, [place(region="Washington")])
    second = report(2, [place()])

    assert compare_geography(first, second)[0].spatial_relation == "country_only"


def test_no_shared_country():
    first = report(1, [place("US")])
    second = report(2, [place("CN")])

    assert not compare_reports(first, second, geography_mode="tiered").compatible


def test_strict_rejects_text_only():
    first = report(1, [place()])
    second = report(2, [place(basis="found_in_text")])

    assert not compare_reports(first, second).compatible


def test_tiered_recovers_text_match():
    first = report(1, [place()])
    second = report(2, [place(basis="found_in_text")])

    match = compare_reports(first, second, geography_mode="tiered")

    assert match.compatible
    assert match.requires_review
    assert match.geography[0].tier == "G2"


def test_incompatible_pathogens():
    first = report(1, [place()])
    second = report(2, [place()], title="Influenza A(H9N2)")

    assert not compare_reports(first, second, geography_mode="tiered").compatible


@pytest.mark.parametrize(
    ("gap", "expected"),
    [(0, True), (30, True), (31, False)],
)
def test_temporal_boundary(gap, expected):
    first = report(1, [place()])
    second = report(2, [place()], gap=gap)

    assert compare_reports(first, second).compatible == expected


def test_operational_report_excluded():
    first = report(1, [place()])
    second = report(
        2,
        [place()],
        title="Expert deployment",
        source="ecdc",
    )

    assert not compare_reports(first, second, geography_mode="tiered").compatible


def test_contextual_association():
    first = report(1, [place()])
    second = report(2, [place()], source="ukhsa")

    match = compare_reports(first, second)

    assert match.compatible
    assert match.association == "contextual_support"


def test_two_contextual_reports_cannot_establish_event():
    first = report(1, [place()], source="ukhsa")
    second = report(2, [place()], source="nathnac")

    assert not compare_reports(first, second).compatible


def test_self_match_rejected():
    first = report(1, [place()])

    assert not compare_reports(first, first).compatible


def test_tiers_are_country_specific():
    first = report(
        1,
        [
            place("KE"),
            place("CD", basis="found_in_text"),
        ],
    )

    second = report(
        2,
        [
            place("KE"),
            place("CD", basis="found_in_text"),
        ],
    )

    tiers = {match.country_code: match.tier for match in compare_geography(first, second)}

    assert tiers == {"CD": "G3", "KE": "G1"}


def test_missing_geography():
    first = report(1, [])
    second = report(2, [place()])

    assert not compare_reports(first, second, geography_mode="tiered").compatible


def test_invalid_mode():
    first = report(1, [place()])
    second = report(2, [place()])

    with pytest.raises(ValueError):
        compare_reports(first, second, geography_mode="invalid")


def test_cluster_prevents_transitive_merging():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], gap=0),
        report(2, [place()], gap=20),
        report(3, [place()], gap=40),
    ]

    clusters = cluster_reports(alerts, max_days=30)

    assert len(clusters) == 2
    assert sorted(len(c.reports) for c in clusters) == [1, 2]


def test_cluster_groups_compatible_reports():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], gap=0),
        report(2, [place()], gap=5),
        report(3, [place()], gap=10),
    ]

    clusters = cluster_reports(alerts)

    assert len(clusters) == 1
    assert len(clusters[0].reports) == 3


def test_context_does_not_merge_clusters():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], gap=0),
        report(2, [place()], gap=40),
        report(3, [place()], gap=20, source="ukhsa"),
    ]

    clusters = cluster_reports(alerts, max_days=30)

    assert len(clusters) == 2
    assert all(len(c.reports) == 1 for c in clusters)
    assert all(len(c.contextual_reports) == 1 for c in clusters)


def test_context_cannot_create_cluster():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], source="ukhsa"),
        report(2, [place()], source="nathnac"),
    ]

    assert cluster_reports(alerts) == ()


def test_multicountry_reports_remain_country_specific():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place("CD"), place("KE")]),
        report(2, [place("CD")]),
        report(3, [place("KE")]),
    ]

    clusters = cluster_reports(alerts)

    members = {c.country_code: {a.alert_id for a in c.reports} for c in clusters}

    assert members == {
        "CD": {1, 2},
        "KE": {1, 3},
    }


def test_disjoint_regions_do_not_cluster():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place(region="Washington")]),
        report(2, [place(region="Texas")]),
    ]

    assert len(cluster_reports(alerts)) == 2


def test_cluster_deterministic():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], gap=0),
        report(2, [place()], gap=10),
        report(3, [place()], gap=40),
    ]

    forward = cluster_reports(alerts)
    reverse = cluster_reports(list(reversed(alerts)))

    assert forward == reverse


def test_cluster_separates_pathogens():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], title="Influenza A(H5N1)"),
        report(2, [place()], title="Influenza A(H9N2)"),
    ]

    assert len(cluster_reports(alerts)) == 2


def test_tiered_cluster_recovers_text_geography():
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place(basis="found_in_text")]),
        report(2, [place(basis="found_in_text")]),
    ]

    assert cluster_reports(alerts) == ()

    clusters = cluster_reports(
        alerts,
        geography_mode="tiered",
    )

    assert len(clusters) == 1
    assert len(clusters[0].reports) == 2
    assert clusters[0].requires_review


def test_single_publisher_evidence():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()]),
        report(2, [place()]),
    ]

    cluster = cluster_reports(alerts)[0]
    summary = summarize_evidence(cluster, alerts)

    assert summary.candidate_report_count == 2
    assert len(summary.all_publishers) == 1
    assert summary.evidence_status == "single_publisher"
    assert summary.independence_status == "not_established"


def test_multiple_contextual_publishers():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()]),
        report(2, [place()], source="ukhsa"),
        report(3, [place()], source="nathnac"),
    ]

    cluster = cluster_reports(alerts)[0]
    summary = summarize_evidence(cluster, alerts)

    assert summary.candidate_report_count == 1
    assert summary.contextual_report_count == 2
    assert len(summary.all_publishers) == 3
    assert summary.evidence_status == "multi_publisher_context"
    assert summary.independence_status == "not_established"


def test_multi_publisher_candidate_cluster():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()]),
        report(2, [place()], source="ecdc"),
    ]

    cluster = cluster_reports(alerts)[0]
    summary = summarize_evidence(cluster, alerts)

    assert len(summary.candidate_publishers) == 2
    assert summary.evidence_status == "multi_publisher_candidate_cluster"
    assert summary.independence_status == "not_established"


def test_cross_cluster_candidate_association_preserved():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()], gap=34),
        report(2, [place()], gap=20),
        report(3, [place()], gap=6),
        report(4, [place()], source="ecdc", gap=0),
    ]

    clusters = cluster_reports(alerts, max_days=30)

    assert len(clusters) == 2

    who_cluster = next(c for c in clusters if len(c.reports) == 3)

    summary = summarize_evidence(who_cluster, alerts, max_days=30)

    assert summary.related_candidate_ids == (4,)
    assert len(summary.related_matches) == 2
    assert summary.evidence_status == "cross_publisher_candidate_association"
    assert summary.independence_status == "not_established"


def test_cross_country_association_excluded():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place("US")]),
        report(2, [place("CN")], source="ecdc"),
    ]

    clusters = cluster_reports(alerts)

    for cluster in clusters:
        summary = summarize_evidence(cluster, alerts)

        assert summary.related_candidate_ids == ()
        assert len(summary.all_publishers) == 1


def test_contextual_reports_not_candidate_corroboration():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(1, [place()]),
        report(
            2,
            [place()],
            source="ecdc",
            title="Influenza A(H5N1) - Monthly update",
        ),
    ]

    cluster = cluster_reports(alerts)[0]
    summary = summarize_evidence(cluster, alerts)

    assert summary.related_candidate_ids == ()
    assert summary.contextual_report_count == 1
    assert summary.evidence_status == "multi_publisher_context"


def test_misattributed_shamonda_report_cannot_match_wnv():
    first = report(
        113,
        [place("FR", basis="found_in_text")],
        title="Record-high West Nile virus infections reported amid spread",
        disease="wnv",
        source="ecdc",
        gap=40,
    )

    second = report(
        8,
        [place("FR")],
        title="Shamonda virus in human - France",
        disease="wnv",
        source="who_don",
        gap=22,
    )

    match = compare_reports(
        first,
        second,
        geography_mode="tiered",
    )

    assert not match.compatible
    assert match.association == "rejected"


def test_misattributed_report_cannot_create_candidate_cluster():
    from travel_triage.event_clusters import cluster_reports

    invalid = report(
        8,
        [place("FR")],
        title="Shamonda virus in human - France",
        disease="wnv",
    )

    assert (
        cluster_reports(
            [invalid],
            geography_mode="tiered",
        )
        == ()
    )


def test_misattributed_report_cannot_corroborate_cluster():
    from travel_triage.corroboration import summarize_evidence
    from travel_triage.event_clusters import cluster_reports

    alerts = [
        report(
            113,
            [place("FR", basis="found_in_text")],
            title="Record-high West Nile virus infections",
            disease="wnv",
            source="ecdc",
            gap=40,
        ),
        report(
            8,
            [place("FR")],
            title="Shamonda virus in human - France",
            disease="wnv",
            source="who_don",
            gap=22,
        ),
    ]

    clusters = cluster_reports(
        alerts,
        geography_mode="tiered",
    )

    assert len(clusters) == 1

    cluster = clusters[0]

    assert {r.alert_id for r in cluster.reports} == {113}

    summary = summarize_evidence(
        cluster,
        alerts,
        geography_mode="tiered",
    )

    assert summary.related_candidate_ids == ()
    assert summary.related_matches == ()
    assert summary.evidence_status == "single_publisher"
