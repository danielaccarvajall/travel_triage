"""Experimental outbreak intelligence dashboard.

Candidate associations are not confirmed outbreak identities
or independent epidemiological evidence.
"""

from datetime import date, timedelta
from urllib.parse import urlsplit

import streamlit as st

from travel_triage.alerts import OutbreakAlert
from travel_triage.corroboration import summarize_evidence
from travel_triage.event_clusters import cluster_reports
from travel_triage.evidence_roles import classify_evidence

SOURCE_NAMES = {
    "who_don": "WHO",
    "cdc_notices": "CDC",
    "ecdc": "ECDC",
    "fcdo": "FCDO",
    "ukhsa": "UKHSA",
    "nathnac": "NaTHNaC",
    "paho": "PAHO",
}

STATUS_NAMES = {
    "single_publisher": "Single publisher",
    "multi_publisher_context": "Multi-publisher context",
    "cross_publisher_candidate_association": "Cross-publisher candidate association",
    "multi_publisher_candidate_cluster": "Multi-publisher candidate group",
}

PATHOGEN_NAMES = {
    "ebola_bundibugyo": "Bundibugyo Ebola",
    "ebola_sudan": "Sudan Ebola",
    "ebola_zaire": "Zaire Ebola",
    "influenza_a_h5n1": "Influenza A(H5N1)",
    "influenza_a_h9n2": "Influenza A(H9N2)",
    "influenza_a_h5n5": "Influenza A(H5N5)",
    "influenza_a_h1n1v": "Influenza A(H1N1)v",
    "mers": "MERS-CoV",
    "wnv": "West Nile virus",
    "polio": "Poliovirus",
}


def publisher_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def pathogen_name(pathogen: str) -> str:
    return PATHOGEN_NAMES.get(
        pathogen,
        pathogen.replace("_", " ").capitalize(),
    )


def build_intelligence(
    alerts: list[OutbreakAlert],
    max_days: int = 30,
    geography_mode: str = "tiered",
):
    """Build intelligence from public surveillance records."""

    clusters = cluster_reports(
        alerts,
        max_days=max_days,
        geography_mode=geography_mode,
    )

    return [
        (
            cluster,
            summarize_evidence(
                cluster,
                alerts,
                max_days=max_days,
                geography_mode=geography_mode,
            ),
        )
        for cluster in clusters
    ]


def render_report(report: OutbreakAlert, country: str):
    """Render original report and country-specific location evidence."""

    role = classify_evidence(report)

    st.text(report.title)

    published = report.published.isoformat() if report.published else "Unknown date"

    st.caption(
        f"{publisher_name(report.source)} | "
        f"{published} | "
        f"{role.role.replace('_', ' ')} | "
        f"Source status: {report.status}"
    )

    locations = []

    for place in report.places:
        if (place.country_code or "").upper() != country:
            continue

        basis = place.location_basis.replace("_", " ") or "unknown attribution"

        locations.append(f"{place.label} ({basis})")

    if locations:
        st.caption("Location evidence: " + "; ".join(sorted(set(locations))))

    try:
        parsed = urlsplit(report.url or "")
        safe_url = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        safe_url = False

    if safe_url:
        st.link_button(
            "Open original source",
            report.url,
        )

    st.divider()


def render_intelligence(
    alerts: list[OutbreakAlert],
    country_names: dict[str, str],
    *,
    alerts_ok: bool = True,
):
    """Display experimental event groups independently of triage."""

    st.subheader("Outbreak Intelligence")

    st.caption("Related surveillance reports grouped by pathogen, geography and publication date.")

    if not alerts_ok:
        st.warning("The surveillance database could not be read. Outbreak intelligence is unavailable.")
        return

    if not alerts:
        st.info("No surveillance records are available.")
        return

    with st.expander(
        "Explore candidate outbreak groups",
        expanded=True,
    ):
        st.caption(
            "Experimental surveillance analysis. Candidate groups "
            "are not confirmed outbreaks. Multiple publishers do "
            "not establish independent confirmation."
        )

        with st.spinner("Analysing surveillance reports..."):
            intelligence = build_intelligence(alerts)

        if not intelligence:
            st.info("No eligible candidate groups were identified.")
            return

        countries = sorted({c.country_code for c, _ in intelligence})

        pathogens = sorted({c.pathogen_id for c, _ in intelligence})

        a, b, c = st.columns(3)

        a.metric(
            "Candidate groups",
            len(intelligence),
        )

        b.metric(
            "Multi-publisher groups",
            sum(len(s.all_publishers) > 1 for _, s in intelligence),
        )

        c.metric(
            "Unique candidate reports",
            len({report.alert_id for cluster, _ in intelligence for report in cluster.reports}),
        )

        st.caption(
            "Counts cover all available records. A multi-country "
            "report can contribute to several country-specific "
            "groups. Historical reports may be included."
        )

        st.divider()

        f1, f2 = st.columns(2)

        country = f1.selectbox(
            "Country",
            [None, *countries],
            format_func=lambda value: "All countries" if value is None else country_names.get(value, value),
            key="intel_country",
        )

        pathogen = f2.selectbox(
            "Pathogen",
            [None, *pathogens],
            format_func=lambda value: "All pathogens" if value is None else pathogen_name(value),
            key="intel_pathogen",
        )

        f3, f4 = st.columns(2)

        evidence = f3.selectbox(
            "Evidence type",
            [None, *STATUS_NAMES],
            format_func=lambda value: "All evidence types" if value is None else STATUS_NAMES[value],
            key="intel_evidence",
        )

        periods = {
            "Last 30 days": 30,
            "Last 90 days": 90,
            "Last 180 days": 180,
            "All available dates": None,
        }

        period = f4.selectbox(
            "Latest candidate publication",
            list(periods),
            index=1,
            key="intel_period",
        )

        days = periods[period]

        cutoff = date.today() - timedelta(days=days) if days is not None else None

        selected = []

        for cluster, summary in intelligence:
            if country and cluster.country_code != country:
                continue

            if pathogen and cluster.pathogen_id != pathogen:
                continue

            if evidence and summary.evidence_status != evidence:
                continue

            latest = max(
                (report.published or date.min for report in cluster.reports),
                default=date.min,
            )

            if cutoff and latest < cutoff:
                continue

            selected.append((cluster, summary, latest))

        selected.sort(
            key=lambda item: (
                -item[2].toordinal(),
                -len(item[1].all_publishers),
                item[0].cluster_id,
            )
        )

        st.caption(
            f"{len(selected)} matching candidate groups. "
            "Matching window: 30 days. "
            "Geography: tiered attribution."
        )

        if not selected:
            st.info("No candidate groups match these filters. This does not rule out infection risk.")
            return

        alert_lookup = {alert.alert_id: alert for alert in alerts}

        page_size = 10
        page_count = (len(selected) + page_size - 1) // page_size

        page = st.selectbox(
            "Results page",
            list(range(1, page_count + 1)),
            key="intel_page",
        )

        start = (page - 1) * page_size

        for cluster, summary, latest in selected[start : start + page_size]:
            country_label = country_names.get(
                cluster.country_code,
                cluster.country_code,
            )

            with st.container(border=True):
                st.markdown(f"**{pathogen_name(cluster.pathogen_id)} — {country_label}**")

                st.caption(
                    STATUS_NAMES[summary.evidence_status] + f" | Latest candidate: {latest.isoformat()}"
                )

                m1, m2, m3 = st.columns(3)

                m1.metric(
                    "Candidate reports",
                    summary.candidate_report_count,
                )

                m2.metric(
                    "Contextual reports",
                    summary.contextual_report_count,
                )

                m3.metric(
                    "Publishers",
                    len(summary.all_publishers),
                )

                st.caption(
                    "Publishers: " + ", ".join(publisher_name(source) for source in summary.all_publishers)
                )

                st.caption("Independent confirmation not established.")

                show_details = st.checkbox(
                    "Inspect evidence and original reports",
                    key=f"intel_details_{cluster.cluster_id}",
                )

                if not show_details:
                    continue

                st.markdown("**Candidate reports**")

                for report in cluster.reports:
                    render_report(
                        report,
                        cluster.country_code,
                    )

                if cluster.contextual_reports:
                    st.markdown("**Contextual evidence**")

                    for report in cluster.contextual_reports:
                        render_report(
                            report,
                            cluster.country_code,
                        )

                if summary.related_candidate_ids:
                    st.markdown("**Related cross-publisher reports**")

                    st.caption("Compatible pairwise associations outside this candidate group.")

                    for report_id in summary.related_candidate_ids:
                        related = alert_lookup.get(report_id)

                        if related:
                            render_report(
                                related,
                                cluster.country_code,
                            )

                    st.markdown("**Geographical matching evidence**")

                    for match in summary.related_matches:
                        for geo in match.geography:
                            if geo.country_code != cluster.country_code:
                                continue

                            st.caption(
                                f"Reports {match.first_id} and "
                                f"{match.second_id} | "
                                f"{match.day_gap} days apart | "
                                f"{geo.tier} | "
                                f"{geo.spatial_relation.replace('_', ' ')}"
                            )

                            if geo.shared_regions:
                                st.caption("Shared regions: " + ", ".join(geo.shared_regions))

                            if geo.shared_cities:
                                st.caption("Shared cities: " + ", ".join(geo.shared_cities))

                    st.caption(
                        "G1: both source-attributed; "
                        "G2: mixed attribution; "
                        "G3: text-extracted geography. "
                        "All associations require review."
                    )
