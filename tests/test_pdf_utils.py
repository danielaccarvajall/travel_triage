"""Tests for shared PDF extraction."""

import pytest

from outbreak_collector.pdf_utils import (
    MAX_PDF_BYTES,
    extract_pdf_text,
)


def test_reject_html():
    with pytest.raises(ValueError, match="not a PDF"):
        extract_pdf_text(b"<html>Not a PDF</html>")


def test_reject_empty_content():
    with pytest.raises(ValueError, match="not a PDF"):
        extract_pdf_text(b"")


def test_reject_oversized_pdf():
    content = b"%PDF-" + b"0" * MAX_PDF_BYTES

    with pytest.raises(ValueError, match="maximum supported size"):
        extract_pdf_text(content)


def test_reject_invalid_page_limit():
    with pytest.raises(ValueError, match="max_pages"):
        extract_pdf_text(b"%PDF-", max_pages=0)
