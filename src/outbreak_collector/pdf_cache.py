"""Disk cache for extracted public surveillance PDF text."""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import time
from pathlib import Path

from outbreak_collector.pdf_utils import fetch_pdf_text

log = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 24 * 60 * 60


class PdfTextCache:
    def __init__(
        self,
        cache_dir: Path | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ):
        if ttl_seconds < 0:
            raise ValueError("Cache TTL cannot be negative")

        self.cache_dir = (
            cache_dir
            if cache_dir is not None
            else Path(
                os.environ.get(
                    "OUTBREAK_PDF_CACHE_DIR",
                    ".cache/outbreak_collector/pdf",
                )
            )
        )

        self.ttl_seconds = ttl_seconds

    def path_for(self, url: str) -> Path:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()

        return self.cache_dir / f"{key}.txt"

    def get(self, http, url: str) -> str:
        path = self.path_for(url)

        try:
            age = time.time() - path.stat().st_mtime

            if 0 <= age < self.ttl_seconds:
                text = path.read_text(encoding="utf-8")

                if text.strip():
                    log.info("PDF cache hit: %s", url)
                    return text

        except OSError:
            pass

        log.info("PDF cache miss: %s", url)

        text = fetch_pdf_text(http, url)

        temporary_path = None

        try:
            self.cache_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.cache_dir,
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                handle.write(text)

            temporary_path.replace(path)

        except OSError as exc:
            log.warning(
                "Could not write PDF cache: %s",
                exc,
            )

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        return text
