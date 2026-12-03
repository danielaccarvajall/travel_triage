"""Experimental outbreak intelligence dashboard.

Candidate associations are not confirmed outbreak identities
or independent epidemiological evidence.
"""

from datetime import date, timedelta
from urllib.parse import urlsplit

import streamlit as st
from babel.dates import format_date

from travel_triage.alerts import OutbreakAlert
from travel_triage.corroboration import summarize_evidence
from travel_triage.event_clusters import cluster_reports
from travel_triage.evidence_roles import classify_evidence
from travel_triage.i18n import Translator

SOURCE_NAMES = {
    "who_don": "WHO",
    "cdc_notices": "CDC",
    "ecdc": "ECDC",
    "fcdo": "FCDO",
    "ukhsa": "UKHSA",
    "nathnac": "NaTHNaC",
    "paho": "PAHO",
}

EVIDENCE_STATUSES = (
    "single_publisher",
    "multi_publisher_context",
    "cross_publisher_candidate_association",
    "multi_publisher_candidate_cluster",
)
EBOLA_PATHOGENS = {"ebola_bundibugyo", "ebola_sudan", "ebola_zaire"}


def publisher_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def pathogen_name(pathogen: str, t: Translator, disease_names: dict[str, str]) -> str:
    if pathogen in EBOLA_PATHOGENS:
        return t(f"intel.{pathogen}")
    prefix = "influenza_a_"
    if pathogen.startswith(prefix):
        subtype = pathogen.removeprefix(prefix)
        return t(
            "intel.influenza_subtype",
            subtype=subtype.upper().removesuffix("V"),
            variant="v" if subtype.endswith("v") else "",
        )
    fallback = {
        "mers": "MERS-CoV",
        "wnv": "West Nile virus",
        "polio": t("intel.poliovirus"),
    }
    return t.disease(
        pathogen,
        fallback.get(pathogen, disease_names.get(pathogen, pathogen.replace("_", " ").capitalize())),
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


def displayed_date(value: date | None, t: Translator) -> str:
    return format_date(value, locale=t.lang) if value and value != date.min else t("intel.unknown_date")


def render_report(report: OutbreakAlert, country: str, country_names: dict[str, str], t: Translator):
    """Render the original title and localised location evidence."""

    role = classify_evidence(report)
    st.text(report.title)
    st.caption(
        t(
            "intel.report_info",
            publisher=publisher_name(report.source),
            published=displayed_date(report.published, t),
            role=t(f"intel.role.{role.role}"),
            status=t(f"status.{report.status}"),
        )
    )
    locations = {
        t(
            "intel.place_with_basis",
            place=place.display_label(
                lambda code: country_names.get(code, code),
                compact=place.precision == "country",
            ),
            basis=t(
                f"intel.basis.{place.location_basis}"
                if place.location_basis in {"stated_by_source", "found_in_text"}
                else "intel.basis.none"
            ),
        )
        for place in report.places
        if (place.country_code or "").upper() == country
    }
    if locations:
        st.caption(t("intel.location_evidence", places=" · ".join(sorted(locations))))

    try:
        parsed = urlsplit(report.url or "")
        safe_url = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        safe_url = False

    if safe_url:
        st.link_button(
            t("signals.open_source"),
            report.url,
        )

    st.divider()


def render_intelligence(
    alerts: list[OutbreakAlert],
    country_names: dict[str, str],
    t: Translator,
    *,
    disease_names: dict[str, str],
    alerts_ok: bool = True,
):
    """Display experimental event groups independently of triage."""

    st.subheader(t("intel.title"))

    st.caption(t("intel.subtitle"))

    if not alerts_ok:
        st.warning(t("intel.unavailable"))
        return

    if not alerts:
        st.info(t("intel.empty"))
        return

    with st.expander(
        t("intel.explore"),
        expanded=True,
    ):
        st.caption(t("intel.disclaimer"))

        with st.spinner(t("intel.analysing")):
            intelligence = build_intelligence(alerts)

        if not intelligence:
            st.info(t("intel.no_candidates"))
            return

        countries = sorted(
            {c.country_code for c, _ in intelligence},
            key=lambda code: country_names.get(code, code).casefold(),
        )

        pathogens = sorted(
            {c.pathogen_id for c, _ in intelligence},
            key=lambda value: pathogen_name(value, t, disease_names).casefold(),
        )

        a, b, c = st.columns(3)

        a.metric(
            t("intel.groups"),
            len(intelligence),
        )

        b.metric(
            t("intel.multi_groups"),
            sum(len(s.all_publishers) > 1 for _, s in intelligence),
        )

        c.metric(
            t("intel.unique_reports"),
            len({report.alert_id for cluster, _ in intelligence for report in cluster.reports}),
        )

        st.caption(t("intel.counts"))

        st.divider()

        f1, f2 = st.columns(2)

        country = f1.selectbox(
            t("intel.country"),
            [None, *countries],
            format_func=lambda value: (
                t("intel.all_countries") if value is None else country_names.get(value, value)
            ),
            key="intel_country",
        )

        pathogen = f2.selectbox(
            t("intel.pathogen"),
            [None, *pathogens],
            format_func=lambda value: (
                t("intel.all_pathogens") if value is None else pathogen_name(value, t, disease_names)
            ),
            key="intel_pathogen",
        )

        f3, f4 = st.columns(2)

        evidence = f3.selectbox(
            t("intel.evidence_type"),
            [None, *EVIDENCE_STATUSES],
            format_func=lambda value: (
                t("intel.all_evidence") if value is None else t(f"intel.status.{value}")
            ),
            key="intel_evidence",
        )

        period = f4.selectbox(
            t("intel.publication_filter"),
            [30, 90, 180, "all"],
            index=1,
            format_func=lambda value: (
                t("intel.all_dates") if value == "all" else t("intel.last_days", n=value)
            ),
            key="intel_period",
        )

        cutoff = date.today() - timedelta(days=period) if isinstance(period, int) else None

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

        st.caption(t("intel.matches", n=len(selected)))

        if not selected:
            st.info(t("intel.no_matches"))
            return

        alert_lookup = {alert.alert_id: alert for alert in alerts}

        page_size = 10
        page_count = (len(selected) + page_size - 1) // page_size

        page = st.selectbox(
            t("intel.page"),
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
                st.markdown(f"**{pathogen_name(cluster.pathogen_id, t, disease_names)} — {country_label}**")

                st.caption(
                    t(
                        "intel.latest",
                        status=t(f"intel.status.{summary.evidence_status}"),
                        published=displayed_date(latest, t),
                    )
                )

                m1, m2, m3 = st.columns(3)

                m1.metric(
                    t("intel.candidate_reports"),
                    summary.candidate_report_count,
                )

                m2.metric(
                    t("intel.contextual_reports"),
                    summary.contextual_report_count,
                )

                m3.metric(
                    t("intel.publishers"),
                    len(summary.all_publishers),
                )

                st.caption(
                    t(
                        "intel.publisher_list",
                        names=", ".join(publisher_name(source) for source in summary.all_publishers),
                    )
                )

                st.caption(t("intel.independent"))

                show_details = st.checkbox(
                    t("intel.inspect"),
                    key=f"intel_details_{cluster.cluster_id}",
                )

                if not show_details:
                    continue

                st.markdown(f"**{t('intel.candidate_reports')}**")

                for report in cluster.reports:
                    render_report(
                        report,
                        cluster.country_code,
                        country_names,
                        t,
                    )

                if cluster.contextual_reports:
                    st.markdown(f"**{t('intel.contextual_evidence')}**")

                    for report in cluster.contextual_reports:
                        render_report(
                            report,
                            cluster.country_code,
                            country_names,
                            t,
                        )

                if summary.related_candidate_ids:
                    st.markdown(f"**{t('intel.related_reports')}**")

                    st.caption(t("intel.outside"))

                    for report_id in summary.related_candidate_ids:
                        related = alert_lookup.get(report_id)

                        if related:
                            render_report(
                                related,
                                cluster.country_code,
                                country_names,
                                t,
                            )

                    st.markdown(f"**{t('intel.geo_evidence')}**")

                    for match in summary.related_matches:
                        for geo in match.geography:
                            if geo.country_code != cluster.country_code:
                                continue

                            st.caption(
                                t(
                                    "intel.geo_match",
                                    first=match.first_id,
                                    second=match.second_id,
                                    gap=match.day_gap,
                                    tier=geo.tier,
                                    relation=t(f"intel.geo.{geo.spatial_relation}"),
                                )
                            )

                            if geo.shared_regions:
                                st.caption(t("intel.shared_regions", places=", ".join(geo.shared_regions)))

                            if geo.shared_cities:
                                st.caption(t("intel.shared_cities", places=", ".join(geo.shared_cities)))

                    st.caption(t("intel.geo_help"))
