"""Shared PDF extraction utilities for surveillance connectors."""

from __future__ import annotations

from io import BytesIO

import pdfplumber

MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 100


def extract_pdf_text(
    content: bytes,
    max_pages: int = MAX_PDF_PAGES,
) -> str:
    """Extract text from a bounded, text-based PDF."""

    if max_pages < 1:
        raise ValueError("max_pages must be positive")

    if not content.startswith(b"%PDF-"):
        raise ValueError("Content is not a PDF")

    if len(content) > MAX_PDF_BYTES:
        raise ValueError("PDF exceeds maximum supported size")

    with pdfplumber.open(BytesIO(content)) as pdf:
        if len(pdf.pages) > max_pages:
            raise ValueError("PDF exceeds maximum supported page count")

        pages = [page.extract_text() or "" for page in pdf.pages]

    text = "\n\n".join(pages).strip()

    if not text:
        raise ValueError("PDF contains no extractable text")

    return text


def fetch_pdf_text(http, url: str) -> str:
    """Download a PDF through the shared polite HTTP client."""

    response = http.get(url)

    return extract_pdf_text(response.content)
