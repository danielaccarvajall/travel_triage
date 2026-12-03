"""Conservative pathogen identity extraction for outbreak event linkage.

Clinical disease identifiers are preserved. Title-based attribution
validation and pathogen subtype resolution determine eligibility for
automatic epidemiological associations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from outbreak_collector.config import load_settings
from outbreak_collector.enrich.diseases import DiseaseMatcher

INFLUENZA_SUBTYPE = re.compile(
    r"\bH(\d{1,2})\s*N(\d{1,2})(?:\s*\))?(v)?\b",
    re.IGNORECASE,
)

EBOLA_PATTERNS = {
    "ebola_bundibugyo": re.compile(
        r"\bbundibugyo\b",
        re.IGNORECASE,
    ),
    "ebola_sudan": re.compile(
        r"\bsudan\s+(?:ebola\s*)?virus\b"
        r"|\bsudan\s+ebolavirus\b",
        re.IGNORECASE,
    ),
    "ebola_zaire": re.compile(
        r"\bzaire\s+(?:ebola\s*)?virus\b"
        r"|\bzaire\s+ebolavirus\b",
        re.IGNORECASE,
    ),
}

BROAD_CATEGORIES = {"h5n1", "ebola"}


@dataclass(frozen=True)
class PathogenIdentity:
    clinical_id: str | None
    pathogen_id: str | None
    specificity: str
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class AttributionValidation:
    stored_id: str | None
    title_ids: tuple[str, ...]
    status: str

    @property
    def supported(self) -> bool:
        return self.status == "supported"


@lru_cache(maxsize=8)
def _load_matcher(
    table: Path,
    aliases: Path,
    table_version: int,
    aliases_version: int,
) -> DiseaseMatcher:
    """Load the shared dictionary, keyed by configuration version."""
    return DiseaseMatcher.from_files(table, aliases)


@lru_cache(maxsize=8192)
def _title_disease_ids(
    matcher: DiseaseMatcher,
    title: str,
) -> tuple[str, ...]:
    """Resolve supported clinical categories from the title only."""
    ids = {d.id for d in matcher.match(title)}

    if INFLUENZA_SUBTYPE.search(title):
        ids.add("h5n1")

    if any(pattern.search(title) for pattern in EBOLA_PATTERNS.values()):
        ids.add("ebola")

    return tuple(sorted(ids))


@lru_cache(maxsize=8192)
def validate_attribution(
    disease_id: str | None,
    title: str,
) -> AttributionValidation:
    """Check whether a stored clinical category is supported by the title.

    Unsupported records are retained in the surveillance database but
    excluded from automatic event linkage.
    """
    if not disease_id or not disease_id.strip():
        return AttributionValidation(None, (), "unclassified")

    disease_id = disease_id.strip().lower()

    settings = load_settings()

    matcher = _load_matcher(
        settings.disease_table,
        settings.disease_aliases,
        settings.disease_table.stat().st_mtime_ns,
        settings.disease_aliases.stat().st_mtime_ns,
    )

    title_ids = _title_disease_ids(matcher, title)

    if disease_id in title_ids:
        status = "supported"
    elif title_ids:
        status = "conflicting_attribution"
    else:
        status = "unsupported_attribution"

    return AttributionValidation(
        stored_id=disease_id,
        title_ids=title_ids,
        status=status,
    )


@lru_cache(maxsize=8192)
def identify_pathogen(
    disease_id: str | None,
    title: str,
) -> PathogenIdentity:
    """Validate attribution before resolving pathogen identity."""

    attribution = validate_attribution(disease_id, title)

    if not attribution.supported:
        return PathogenIdentity(
            attribution.stored_id,
            None,
            attribution.status,
        )

    disease_id = attribution.stored_id

    if disease_id == "h5n1":
        candidates = {
            f"influenza_a_h{h}n{n}{variant.lower()}" for h, n, variant in INFLUENZA_SUBTYPE.findall(title)
        }

    elif disease_id == "ebola":
        candidates = {pathogen for pathogen, pattern in EBOLA_PATTERNS.items() if pattern.search(title)}

    else:
        return PathogenIdentity(
            disease_id,
            disease_id,
            "clinical_category",
            (disease_id,),
        )

    ordered = tuple(sorted(candidates))

    if len(ordered) == 1:
        return PathogenIdentity(
            disease_id,
            ordered[0],
            "explicit_subtype",
            ordered,
        )

    if len(ordered) > 1:
        return PathogenIdentity(
            disease_id,
            None,
            "multiple_subtypes",
            ordered,
        )

    return PathogenIdentity(
        disease_id,
        None,
        "unspecified_subtype",
    )


def pathogen_compatible(
    first: PathogenIdentity,
    second: PathogenIdentity,
) -> bool:
    """Conservative compatibility for automatic event linkage."""

    if not first.clinical_id or not second.clinical_id:
        return False

    if first.clinical_id != second.clinical_id:
        return False

    if not first.pathogen_id or not second.pathogen_id:
        return False

    return first.pathogen_id == second.pathogen_id


def clear_pathogen_caches() -> None:
    """Invalidate cached attribution and pathogen identities."""
    identify_pathogen.cache_clear()
    validate_attribution.cache_clear()
    _title_disease_ids.cache_clear()
    _load_matcher.cache_clear()


@lru_cache(maxsize=1)
def _configuration_version() -> tuple[Path, Path, int, int]:
    settings = load_settings()

    return (
        settings.disease_table,
        settings.disease_aliases,
        settings.disease_table.stat().st_mtime_ns,
        settings.disease_aliases.stat().st_mtime_ns,
    )


def refresh_pathogen_caches() -> None:
    """Check configuration changes outside the pairwise matching loop."""
    previous = _configuration_version()

    _configuration_version.cache_clear()
    current = _configuration_version()

    if previous != current:
        clear_pathogen_caches()
