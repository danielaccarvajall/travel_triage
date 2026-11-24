"""Shared test fixtures.

All source fixtures in tests/fixtures/sources are trimmed copies of the real
responses downloaded on 2026-11-24, so the parsers are tested against what the
agencies actually publish, without network access.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from outbreak_collector.config import PROJECT_ROOT
from outbreak_collector.enrich.diseases import DiseaseMatcher
from outbreak_collector.enrich.geo import Gazetteer, GeoResolver

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / "sources" / name).read_text(encoding="utf-8")


def json_fixture(name: str):
    return json.loads(read_fixture(name))


@pytest.fixture(scope="session")
def diseases() -> DiseaseMatcher:
    return DiseaseMatcher.from_files(
        PROJECT_ROOT / "config" / "disease_reference.csv",
        PROJECT_ROOT / "config" / "disease_aliases.toml",
    )


@pytest.fixture(scope="session")
def gazetteer() -> Gazetteer:
    # A small GeoNames sample (15 countries, cities > 50,000 inhabitants).
    return Gazetteer.from_files(FIXTURES / "geonames")


@pytest.fixture(scope="session")
def nlp():
    spacy = pytest.importorskip("spacy")
    try:
        return spacy.load("en_core_web_sm", disable=["lemmatizer", "attribute_ruler", "tagger", "parser"])
    except OSError:
        pytest.skip("spaCy model en_core_web_sm not installed")


@pytest.fixture(scope="session")
def resolver(gazetteer, nlp, diseases) -> GeoResolver:
    return GeoResolver(gazetteer, nlp=nlp, is_disease_name=diseases.mentions)


@pytest.fixture(scope="session")
def resolver_no_ner(gazetteer, diseases) -> GeoResolver:
    """Resolver without spaCy: only source fields + gazetteer scan."""
    return GeoResolver(gazetteer, nlp=None, is_disease_name=diseases.mentions)
