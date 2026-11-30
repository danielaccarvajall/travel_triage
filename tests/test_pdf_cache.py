"""Tests for the surveillance PDF text cache."""

import os
import time
from unittest.mock import Mock

import pytest

from outbreak_collector.pdf_cache import PdfTextCache

URL = "https://example.com/report.pdf"


def test_cache_hit(tmp_path, monkeypatch):
    fetch = Mock(return_value="Public report text")

    monkeypatch.setattr(
        "outbreak_collector.pdf_cache.fetch_pdf_text",
        fetch,
    )

    cache = PdfTextCache(cache_dir=tmp_path)

    assert cache.get(None, URL) == "Public report text"
    assert cache.get(None, URL) == "Public report text"

    assert fetch.call_count == 1


def test_expired_cache(tmp_path, monkeypatch):
    fetch = Mock(side_effect=["Old report", "Updated report"])

    monkeypatch.setattr(
        "outbreak_collector.pdf_cache.fetch_pdf_text",
        fetch,
    )

    cache = PdfTextCache(
        cache_dir=tmp_path,
        ttl_seconds=60,
    )

    assert cache.get(None, URL) == "Old report"

    old_time = time.time() - 120

    os.utime(
        cache.path_for(URL),
        (old_time, old_time),
    )

    assert cache.get(None, URL) == "Updated report"
    assert fetch.call_count == 2


def test_different_urls_have_different_keys(tmp_path):
    cache = PdfTextCache(cache_dir=tmp_path)

    assert cache.path_for(URL) != cache.path_for("https://example.com/another.pdf")


def test_failed_download_not_cached(tmp_path, monkeypatch):
    fetch = Mock(side_effect=ValueError("Invalid PDF"))

    monkeypatch.setattr(
        "outbreak_collector.pdf_cache.fetch_pdf_text",
        fetch,
    )

    cache = PdfTextCache(cache_dir=tmp_path)

    with pytest.raises(ValueError):
        cache.get(None, URL)

    assert not cache.path_for(URL).exists()


def test_empty_cache_refetched(tmp_path, monkeypatch):
    fetch = Mock(return_value="Valid report")

    monkeypatch.setattr(
        "outbreak_collector.pdf_cache.fetch_pdf_text",
        fetch,
    )

    cache = PdfTextCache(cache_dir=tmp_path)

    cache.path_for(URL).write_text("")

    assert cache.get(None, URL) == "Valid report"
    assert fetch.call_count == 1
