"""PAHO epidemiological alerts and updates connector."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from outbreak_collector.connectors.base import Connector
from outbreak_collector.models import (
    AlertKind,
    AlertStatus,
    RawItem,
    SourceAuthority,
    SourceType,
)
from outbreak_collector.pdf_cache import PdfTextCache

log = logging.getLogger(__name__)

BASE_URL = "https://www.paho.org"
LISTING_URL = f"{BASE_URL}/en/epidemiological-alerts-and-updates"

DATE_PATTERN = re.compile(r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*$")

REPORT_PATTERN = re.compile(
    r"^(?:epidemiological|epiemiological)\s+(?:alert|update)\b",
    re.IGNORECASE,
)

SUPPORTED_DISEASES = (
    "mpox",
    "dengue",
    "chikungunya",
)

DISEASE_PATTERN = re.compile(
    r"\b(mpox|dengue|chikungunya)\b",
    re.IGNORECASE,
)

COUNTRY_PATTERN = re.compile(r"^In\s+((?:the\s+)?[A-Z][A-Za-zÀ-ÿ .’'\-]{1,60}),\s*")

SECTION_PATTERN = re.compile(
    r"^Summary of the (dengue|chikungunya) situation",
    re.IGNORECASE,
)

STOP_PATTERN = re.compile(
    r"^(?:References|Recommendations|"
    r"Guidance|Guidelines|Advice|"
    r"Integrated Surveillance)\b",
    re.IGNORECASE,
)

FOOTER_PATTERN = re.compile(
    r"^(?:Pan American Health Organization\s*[•·]|"
    r"\s*-\s*\d+\s*-\s*$|"
    r"\s*\d+\s*$)"
)

FIGURE_PATTERN = re.compile(
    r"^(?:Figure|Table)\s+\d+\.",
    re.IGNORECASE,
)

CASE_PATTERN = re.compile(
    r"\b(?:cases?|transmission|infections?)\b",
    re.IGNORECASE,
)

# Conservative initial geographical coverage.
# Final validation is performed by the shared gazetteer.
COUNTRIES = {
    "Argentina",
    "Bolivia",
    "Brazil",
    "Canada",
    "Chile",
    "Colombia",
    "Costa Rica",
    "Cuba",
    "Ecuador",
    "El Salvador",
    "French Guiana",
    "Guyana",
    "Honduras",
    "Mexico",
    "Panama",
    "Peru",
    "Suriname",
    "the United States",
    "the United States of America",
    "United States",
    "United States of America",
}


@dataclass(frozen=True)
class PahoDocument:
    title: str
    url: str
    published_at: datetime


def discover_documents(
    html: str,
    max_documents: int = 10,
) -> list[PahoDocument]:
    """Discover supported epidemiological reports."""

    soup = BeautifulSoup(html, "lxml")
    documents = []
    seen = set()

    for link in soup.select("a[href]"):
        title = link.get_text(" ", strip=True)
        url = urljoin(BASE_URL, link["href"])
        parsed = urlparse(url)

        if parsed.scheme != "https":
            continue

        if parsed.hostname != "www.paho.org":
            continue

        if not parsed.path.startswith("/en/documents/"):
            continue

        if url in seen or not REPORT_PATTERN.match(title):
            continue

        if not (DISEASE_PATTERN.search(title) or AVIAN_TITLE.search(title)):
            continue

        match = DATE_PATTERN.search(title)

        if not match:
            continue

        try:
            published_at = datetime.strptime(match.group(1), "%d %B %Y").replace(tzinfo=UTC)
        except ValueError:
            continue

        documents.append(
            PahoDocument(
                title=title,
                url=url,
                published_at=published_at,
            )
        )

        seen.add(url)

    documents.sort(
        key=lambda document: document.published_at,
        reverse=True,
    )

    return documents[:max_documents]


def extract_pdf_url(html: str) -> str:
    """Extract the official PDF link from a document page."""

    soup = BeautifulSoup(html, "lxml")
    main = soup.find("main") or soup

    for link in main.select("a[href]"):
        url = urljoin(BASE_URL, link["href"])
        parsed = urlparse(url)

        if (
            parsed.scheme == "https"
            and parsed.hostname == "www.paho.org"
            and parsed.path.lower().endswith(".pdf")
        ):
            return url

    raise ValueError("No supported PAHO PDF link found")


def normalise_country(country: str) -> str:
    """Normalise selected PAHO country names."""

    if country in {
        "the United States",
        "the United States of America",
        "United States of America",
    }:
        return "United States"

    return country


FOOTNOTE_START = re.compile(
    r"^\d{1,2}\s+(?:This subregion|It includes|"
    r"Last outbreak|Please note|Thttps?://)",
    re.IGNORECASE,
)

PAGE_END = re.compile(
    r"^(?:-\s*\d+\s*-|\d+|"
    r"Pan American Health Organization\s*[•·].*)$"
)


def clean_pdf_lines(text: str) -> list[str]:
    """Remove observed PDF footnotes and page furniture."""

    cleaned = []
    in_footnote = False

    for raw_line in text.splitlines():
        line = raw_line.strip()

        if PAGE_END.match(line):
            in_footnote = False
            continue

        if FOOTNOTE_START.match(line):
            in_footnote = True
            continue

        if in_footnote:
            continue

        if FOOTER_PATTERN.match(line):
            continue

        if line:
            cleaned.append(line)

    return cleaned


def extract_country_evidence(
    text: str,
    title: str,
    report_year: int,
) -> dict[tuple[str, str], str]:
    """Extract conservative disease-country evidence blocks."""

    title_diseases = {match.lower() for match in DISEASE_PATTERN.findall(title)}

    disease = next(iter(title_diseases)) if len(title_diseases) == 1 else None

    # Mpox requires its selected-country section.
    in_section = False

    current_country = None
    buffer = []
    evidence = {}

    def flush():
        nonlocal current_country, buffer

        if current_country and disease and buffer:
            passage = " ".join(buffer).strip()

            if (
                CASE_PATTERN.search(passage)
                and str(report_year) in passage
                and re.search(
                    rf"\b{re.escape(disease)}\b",
                    passage,
                    re.IGNORECASE,
                )
            ):
                key = (disease, current_country)

                if key not in evidence:
                    evidence[key] = passage
                else:
                    evidence[key] += "\n\n" + passage

        current_country = None
        buffer = []

    for raw_line in clean_pdf_lines(text):
        line = raw_line.strip()

        if not line or FOOTER_PATTERN.match(line):
            continue

        if STOP_PATTERN.match(line):
            flush()
            break

        section = SECTION_PATTERN.match(line)

        if section:
            flush()
            disease = section.group(1).lower()
            in_section = disease in title_diseases
            continue

        if line.lower().startswith("summary of the situation in selected countries"):
            flush()
            in_section = disease == "mpox"
            continue

        if not in_section or disease not in SUPPORTED_DISEASES:
            continue

        country_match = COUNTRY_PATTERN.match(line)

        if country_match:
            flush()

            country = country_match.group(1).strip()

            if country in COUNTRIES:
                current_country = normalise_country(country)
                buffer = [line]

            continue

        if FIGURE_PATTERN.match(line):
            flush()
            continue

        if line.startswith(("Source:", "Note:")):
            flush()
            continue

        if current_country:
            buffer.append(line)

    flush()

    return evidence


AVIAN_TITLE = re.compile(
    r"\bavian influenza\b",
    re.IGNORECASE,
)

HUMAN_SECTION = re.compile(
    r"^Human infections with avian influenza",
    re.IGNORECASE,
)

RECENT_HUMAN_CASES = re.compile(
    r"\bDuring\s+"
    r"(?P<period>[^.]{1,100}?)"
    r"(?P<year>20\d{2}),\s+"
    r"(?P<cases>[\w,]+)\s+confirmed human cases"
    r"\s+of avian influenza\s+"
    r"A\(H5(?:N\d+)?\)\s+virus infection"
    r"\s+were reported in\s+"
    r"(?P<country>[^:.;]+)",
    re.IGNORECASE,
)


def extract_avian_evidence(
    text: str,
    report_year: int,
) -> dict[tuple[str, str], str]:
    """Extract explicitly reported recent human H5 infections.

    Animal outbreaks and cumulative multinational historical
    totals are deliberately excluded.
    """

    lines = []
    in_human_section = False

    for line in clean_pdf_lines(text):
        if HUMAN_SECTION.match(line):
            in_human_section = True
            continue

        if not in_human_section:
            continue

        if STOP_PATTERN.match(line):
            break

        if re.match(r"^Figure\s+\d+", line):
            break

        lines.append(line)

    passage = " ".join(lines)

    matches = [
        match for match in RECENT_HUMAN_CASES.finditer(passage) if int(match.group("year")) == report_year
    ]

    # Only accept an unambiguous single-country narrative.
    if len(matches) != 1:
        return {}

    match = matches[0]
    country = match.group("country").strip()

    if country not in COUNTRIES:
        return {}

    country = normalise_country(country)

    # Preserve the recent case narrative, excluding the
    # preceding multinational cumulative summary.
    evidence = passage[match.start() :].strip()

    return {
        ("avian influenza", country): evidence,
    }


def build_records(
    document: PahoDocument,
    pdf_text: str,
    pdf_url: str,
) -> list[RawItem]:
    """Convert extracted evidence into structured raw items."""

    if AVIAN_TITLE.search(document.title):
        evidence = extract_avian_evidence(
            pdf_text,
            document.published_at.year,
        )
    else:
        evidence = extract_country_evidence(
            pdf_text,
            document.title,
            document.published_at.year,
        )

    items = []

    for (disease, country), passage in evidence.items():
        identity = "|".join(
            [
                document.url,
                disease,
                country.casefold(),
            ]
        )

        item_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

        items.append(
            RawItem(
                source="paho",
                source_item_id=item_id,
                title=f"{disease.title()} — {country}",
                url=document.url,
                published_at=document.published_at,
                text=(
                    f"PAHO epidemiological report: "
                    f"{document.title}\n\n"
                    f"Reporting country: {country}\n\n"
                    f"{passage}"
                ),
                country_hints=[country],
                status=AlertStatus.UNKNOWN,
                status_reason=(
                    "Country-specific epidemiological report; "
                    "current local transmission not established "
                    "by automated extraction"
                ),
                extra={
                    "disease": disease,
                    "country": country,
                    "document_url": document.url,
                    "pdf_url": pdf_url,
                    "report_title": document.title,
                    "transmission_status": "not_assessed",
                },
            )
        )

    return items


class PahoConnector(Connector):
    """Collect structured evidence from PAHO reports."""

    name = "paho"
    label = "PAHO Epidemiological Alerts"

    source_type = SourceType.OFFICIAL
    source_authority = SourceAuthority.OFFICIAL_AGENCY
    alert_kind = AlertKind.OUTBREAK_REPORT

    keep_unmatched = False
    listing_is_complete = False
    has_details = False
    strict_country_hints = True

    def __init__(self, max_documents: int = 5):
        self.max_documents = max_documents

    def fetch(self, http) -> list[tuple[PahoDocument, str, str]]:
        """Download report metadata and PDF text."""

        documents = discover_documents(
            http.get_text(LISTING_URL),
            max_documents=self.max_documents,
        )

        if not documents:
            raise ValueError("No supported PAHO documents discovered")

        payload = []

        for document in documents:
            html = http.get_text(document.url)
            pdf_url = extract_pdf_url(html)
            pdf_text = PdfTextCache().get(http, pdf_url)

            payload.append((document, pdf_url, pdf_text))

        return payload

    def parse(
        self,
        payload: list[tuple[PahoDocument, str, str]],
    ) -> list[RawItem]:
        """Convert downloaded reports into raw items offline."""

        items = []

        for document, pdf_url, pdf_text in payload:
            records = build_records(
                document,
                pdf_text,
                pdf_url,
            )

            log.info(
                "PAHO: %s -> %d records",
                document.title,
                len(records),
            )

            items.extend(records)

        if not items:
            raise ValueError("No supported PAHO evidence extracted")

        return items

    def disease_match_inputs(self, item: RawItem) -> tuple[str, str]:
        return item.extra["disease"], ""

    def geo_match_inputs(self, item: RawItem) -> tuple[str, str, list[str]]:
        return "", "", item.country_hints
