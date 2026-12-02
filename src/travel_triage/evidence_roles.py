"""Evidence roles for epidemiological event linkage.

Publisher authority and document purpose are separate concepts.
An authoritative document is not necessarily direct case evidence.
"""

import re
from dataclasses import dataclass

from travel_triage.alerts import OutbreakAlert


@dataclass(frozen=True)
class EvidenceRole:
    role: str
    event_candidate: bool
    reason: str


CONTEXT_ONLY_SOURCES = {
    "fcdo",
    "ukhsa",
    "nathnac",
    "paho",
}

SURVEILLANCE_TERMS = (
    "monitoring human cases",
    "seasonal surveillance",
    "influenza overview",
    "monthly surveillance",
    "weekly surveillance",
    "worldwide overview",
    "global update",
    "global situation",
    "monthly report",
    "monthly update",
    "weekly report",
    "monthly monitoring",
    "monthly mpox surveillance",
    "monitoring global outbreaks",
    "monitoring european outbreaks",
)

ASSESSMENT_TERMS = (
    "risk assessment",
    "threat assessment",
    "scientific advice",
    "rapid outbreak assessment",
)

YEAR_RANGE = re.compile(r"\b20\d{2}\s*[-–—]\s*20\d{2}\b")


def classify_evidence(alert: OutbreakAlert) -> EvidenceRole:
    """Classify document purpose for conservative event linkage."""

    title = " ".join(alert.title.casefold().split())

    if alert.source == "ecdc":
        if title.startswith("expert deployment"):
            return EvidenceRole(
                "operational",
                False,
                "Operational deployment announcement.",
            )

        if "ecdc: on air" in title or "podcast" in title:
            return EvidenceRole(
                "educational",
                False,
                "Educational or media content.",
            )

    if alert.alert_kind == "travel_advice":
        return EvidenceRole(
            "travel_advice",
            False,
            "Travel advice is not direct case evidence.",
        )

    if alert.alert_kind == "travel_notice":
        return EvidenceRole(
            "travel_notice",
            False,
            "Travel notice provides contextual support.",
        )

    if any(term in title for term in ASSESSMENT_TERMS):
        return EvidenceRole(
            "risk_assessment",
            False,
            "Assessment or guidance document.",
        )

    if (
        (alert.severity or "").strip().casefold() == "periodic monitoring"
        or any(term in title for term in SURVEILLANCE_TERMS)
        or (alert.source == "ecdc" and bool(YEAR_RANGE.search(title)))
    ):
        return EvidenceRole(
            "surveillance_summary",
            False,
            "Aggregated or periodic surveillance.",
        )

    if not alert.disease_id:
        return EvidenceRole(
            "unclassified",
            False,
            "No supported disease identity.",
        )

    if alert.source in CONTEXT_ONLY_SOURCES:
        return EvidenceRole(
            "surveillance_summary",
            False,
            "Source currently restricted to contextual evidence.",
        )

    if alert.alert_kind == "outbreak_report":
        return EvidenceRole(
            "outbreak_report",
            True,
            "Candidate outbreak report; further validation required.",
        )

    return EvidenceRole(
        "unclassified",
        False,
        "Document role could not be established.",
    )
