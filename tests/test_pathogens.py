"""Tests for epidemiological pathogen identification."""

import pytest

from outbreak_collector.enrich.pathogens import (
    identify_pathogen,
    pathogen_compatible,
)


@pytest.mark.parametrize(
    ("disease", "title", "expected"),
    [
        (
            "h5n1",
            "Influenza A(H5N1) - China",
            "influenza_a_h5n1",
        ),
        (
            "h5n1",
            "Avian influenza A(H9N2) - China",
            "influenza_a_h9n2",
        ),
        (
            "h5n1",
            "Human infection with A(H5N5)",
            "influenza_a_h5n5",
        ),
        (
            "h5n1",
            "Avian influenza overview June-August 2026",
            None,
        ),
        (
            "h5n1",
            "Avian influenza A(H5N1) and A(H9N2)",
            None,
        ),
        (
            "ebola",
            "Ebola disease caused by Bundibugyo virus",
            "ebola_bundibugyo",
        ),
        (
            "ebola",
            "Sudan virus disease in Uganda",
            "ebola_sudan",
        ),
        (
            "ebola",
            "Zaire ebolavirus outbreak",
            "ebola_zaire",
        ),
        (
            "ebola",
            "Ebola outbreak in Uganda",
            None,
        ),
        (
            "ebola",
            "Ebola outbreak in Sudan",
            None,
        ),
        (
            "mers",
            "Middle East respiratory syndrome - Qatar",
            "mers",
        ),
        (
            None,
            "Shamonda virus in human - France",
            None,
        ),
    ],
)
def test_identify_pathogen(disease, title, expected):
    identity = identify_pathogen(disease, title)

    assert identity.clinical_id == disease
    assert identity.pathogen_id == expected


def test_multiple_subtypes_preserved():
    identity = identify_pathogen(
        "h5n1",
        "Influenza A(H5N1) and A(H9N2)",
    )

    assert identity.specificity == "multiple_subtypes"
    assert identity.candidates == (
        "influenza_a_h5n1",
        "influenza_a_h9n2",
    )


def test_different_influenza_subtypes_incompatible():
    first = identify_pathogen("h5n1", "Influenza A(H5N1)")
    second = identify_pathogen("h5n1", "Influenza A(H9N2)")

    assert not pathogen_compatible(first, second)


def test_same_subtype_compatible():
    first = identify_pathogen("h5n1", "Influenza A(H9N2)")
    second = identify_pathogen("h5n1", "Avian influenza H9N2")

    assert pathogen_compatible(first, second)


def test_unspecified_subtype_not_automatically_compatible():
    first = identify_pathogen("ebola", "Ebola outbreak")
    second = identify_pathogen("ebola", "Bundibugyo virus")

    assert not pathogen_compatible(first, second)


def test_unspecified_subtypes_not_automatically_compatible():
    first = identify_pathogen("ebola", "Ebola outbreak")
    second = identify_pathogen("ebola", "Ebola update")

    assert not pathogen_compatible(first, second)


def test_different_diseases_incompatible():
    first = identify_pathogen("mers", "MERS")
    second = identify_pathogen("measles", "Measles")

    assert not pathogen_compatible(first, second)


def test_unclassified_reports_incompatible():
    first = identify_pathogen(None, "Unknown disease")
    second = identify_pathogen(None, "Unknown disease")

    assert not pathogen_compatible(first, second)


@pytest.mark.parametrize(
    "title",
    [
        "Swine influenza A(H1N1)v — Brazil",
        "Swine influenza H1N1v",
        "Variant influenza A(H1N1)V",
    ],
)
def test_influenza_variant_preserved(title):
    identity = identify_pathogen("h5n1", title)

    assert identity.pathogen_id == "influenza_a_h1n1v"


def test_variant_and_nonvariant_not_automatically_linked():
    first = identify_pathogen("h5n1", "Influenza A(H1N1)v")
    second = identify_pathogen("h5n1", "Influenza A(H1N1)")

    assert not pathogen_compatible(first, second)


@pytest.mark.parametrize(
    ("disease", "title"),
    [
        ("wnv", "Shamonda virus in human - France"),
        ("measles", "Hantavirus outbreak linked to cruise ship travel"),
        ("plague", "Pneumonia of unknown origin"),
    ],
)
def test_unsupported_stored_attribution(disease, title):
    identity = identify_pathogen(disease, title)

    assert identity.clinical_id == disease
    assert identity.pathogen_id is None
    assert identity.specificity == "unsupported_attribution"


@pytest.mark.parametrize(
    ("disease", "title"),
    [
        ("wnv", "Measles outbreak in France"),
        ("measles", "Dengue outbreak in Brazil"),
        ("mers", "West Nile virus infections in Europe"),
    ],
)
def test_conflicting_stored_attribution(disease, title):
    identity = identify_pathogen(disease, title)

    assert identity.clinical_id == disease
    assert identity.pathogen_id is None
    assert identity.specificity == "conflicting_attribution"


@pytest.mark.parametrize(
    ("disease", "title"),
    [
        ("wnv", "Record-high West Nile virus infections"),
        ("mers", "Middle East respiratory syndrome - Qatar"),
        ("measles", "Measles outbreak in Canada"),
        ("dengue", "Dengue and chikungunya - Brazil"),
        ("chikungunya", "Dengue and chikungunya - Brazil"),
    ],
)
def test_supported_stored_attribution(disease, title):
    identity = identify_pathogen(disease, title)

    assert identity.clinical_id == disease
    assert identity.pathogen_id == disease


def test_shamonda_cannot_match_west_nile():
    first = identify_pathogen(
        "wnv",
        "Shamonda virus in human - France",
    )

    second = identify_pathogen(
        "wnv",
        "Record-high West Nile virus infections",
    )

    assert not pathogen_compatible(first, second)


def test_explicit_subtype_supports_clinical_category():
    identity = identify_pathogen(
        "h5n1",
        "Human infection with A(H5N5)",
    )

    assert identity.pathogen_id == "influenza_a_h5n5"


def test_attribution_validation_exposes_title_evidence():
    from outbreak_collector.enrich.pathogens import validate_attribution

    result = validate_attribution(
        "wnv",
        "Measles outbreak in France",
    )

    assert result.stored_id == "wnv"
    assert "measles" in result.title_ids
    assert result.status == "conflicting_attribution"
    assert not result.supported


def test_repeated_pathogen_identity_is_cached():
    from outbreak_collector.enrich.pathogens import (
        clear_pathogen_caches,
    )

    clear_pathogen_caches()

    first = identify_pathogen(
        "wnv",
        "West Nile virus infections",
    )

    second = identify_pathogen(
        "wnv",
        "West Nile virus infections",
    )

    assert first == second
    assert identify_pathogen.cache_info().hits == 1
    assert identify_pathogen.cache_info().misses == 1


def test_pathogen_cache_can_be_cleared():
    from outbreak_collector.enrich.pathogens import (
        clear_pathogen_caches,
        validate_attribution,
    )

    identify_pathogen(
        "wnv",
        "West Nile virus infections",
    )

    clear_pathogen_caches()

    assert identify_pathogen.cache_info().currsize == 0
    assert validate_attribution.cache_info().currsize == 0


def test_configuration_change_invalidates_identity(
    tmp_path,
    monkeypatch,
):
    from outbreak_collector.config import load_settings
    from outbreak_collector.enrich.pathogens import (
        clear_pathogen_caches,
        refresh_pathogen_caches,
    )

    settings = load_settings()

    aliases = tmp_path / "aliases.toml"

    aliases.write_text(
        settings.disease_aliases.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    clear_pathogen_caches()
    refresh_pathogen_caches()

    try:
        first = identify_pathogen(
            "wnv",
            "West Nile virus infections",
        )

        assert first.pathogen_id == "wnv"

        aliases.write_text(
            '[aliases]\nwnv = ["Synthetic alias"]\n',
            encoding="utf-8",
        )

        monkeypatch.setenv(
            "TT_DISEASE_ALIASES",
            str(aliases),
        )

        refresh_pathogen_caches()

        second = identify_pathogen(
            "wnv",
            "West Nile virus infections",
        )

        assert second.pathogen_id is None
        assert second.specificity == "unsupported_attribution"

    finally:
        monkeypatch.undo()
        clear_pathogen_caches()
        refresh_pathogen_caches()
