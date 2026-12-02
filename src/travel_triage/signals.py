"""Read public surveillance leads from the reviewed, version-controlled register."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .reference import CONFIG_DIR

SIGNALS_FILE = CONFIG_DIR / "outbreak_signals.json"


@dataclass(frozen=True)
class SignalReview:
    status: str
    reviewer: str
    reviewed_on: date
    rationale: str
    evidence_url: str | None


@dataclass(frozen=True)
class OutbreakSignal:
    title: str
    publisher: str
    source_url: str
    published: date
    country_code: str
    place: str
    review: SignalReview | None

    @property
    def status(self) -> str:
        return self.review.status if self.review else "pending"


def _text(record: dict, field: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty text")
    return value.strip()


def _public_url(record: dict, field: str) -> str:
    value = _text(record, field)
    url = urlsplit(value)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value)
    ):
        raise ValueError(f"{field} must be a public HTTP(S) link without credentials")
    return value


def _review(record: dict, published: date, source_url: str) -> SignalReview:
    if not isinstance(record, dict):
        raise ValueError("review must be an object")
    status = _text(record, "status")
    if status not in {"pending", "corroborated", "dismissed"}:
        raise ValueError("review status must be pending, corroborated or dismissed")
    reviewed_on = date.fromisoformat(_text(record, "reviewed_on"))
    if reviewed_on < published:
        raise ValueError("the review date cannot precede publication")
    evidence = _public_url(record, "evidence_url") if "evidence_url" in record else None
    if status == "corroborated" and (not evidence or evidence == source_url):
        raise ValueError("a corroborated signal requires a separate evidence link")
    return SignalReview(status, _text(record, "reviewer"), reviewed_on, _text(record, "rationale"), evidence)


def load_signals(path: Path = SIGNALS_FILE) -> list[OutbreakSignal]:
    """Read the register locally, without fetching any report or creating outbreak alerts."""
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("outbreak signals must be a list")
    signals = []
    sources = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("each outbreak signal must be an object")
        country = _text(record, "country_code")
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise ValueError("country_code must be a two-letter uppercase country code")
        published = date.fromisoformat(_text(record, "published"))
        source = _public_url(record, "source_url")
        if source in sources:
            raise ValueError(f"duplicate signal URL: {source}")
        sources.add(source)
        review = _review(record["review"], published, source) if "review" in record else None
        signals.append(
            OutbreakSignal(
                _text(record, "title"),
                _text(record, "publisher"),
                source,
                published,
                country,
                _text(record, "place"),
                review,
            )
        )
    return sorted(signals, key=lambda signal: signal.published, reverse=True)
