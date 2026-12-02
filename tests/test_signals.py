import json

import pytest

from travel_triage.signals import load_signals

SIGNAL = {
    "title": "Reported illness cluster",
    "publisher": "Example outlet",
    "source_url": "https://example.org/article",
    "published": "2026-11-29",
    "country_code": "GB",
    "place": "Example district",
}
REVIEW = {
    "status": "corroborated",
    "reviewer": "team-reviewer",
    "reviewed_on": "2026-11-30",
    "rationale": "A separate public bulletin describes the same event.",
    "evidence_url": "https://example.com/bulletin",
}


def test_repository_signal_register_can_be_loaded():
    load_signals()


def test_signal_register_loads_pending_and_reviewed_entries(tmp_path):
    path = tmp_path / "signals.json"
    records = [
        SIGNAL,
        {**SIGNAL, "source_url": "https://example.org/second", "published": "2026-11-30", "review": REVIEW},
    ]
    path.write_text(json.dumps(records), encoding="utf-8")

    reviewed, pending = load_signals(path)
    assert (reviewed.status, pending.status) == ("corroborated", "pending")
    assert reviewed.review.reviewer == "team-reviewer"
    assert reviewed.review.evidence_url == REVIEW["evidence_url"]
    assert pending.review is None


@pytest.mark.parametrize(
    ("records", "error"),
    [
        ([SIGNAL, SIGNAL], "duplicate signal URL"),
        ([{**SIGNAL, "source_url": "javascript:alert(1)"}], "public HTTP"),
        ([{**SIGNAL, "review": {**REVIEW, "reviewer": " "}}], "reviewer"),
        ([{**SIGNAL, "review": {**REVIEW, "reviewed_on": "2026-11-28"}}], "review date"),
        ([{**SIGNAL, "review": {**REVIEW, "evidence_url": SIGNAL["source_url"]}}], "separate evidence"),
    ],
)
def test_signal_register_rejects_invalid_entries(tmp_path, records, error):
    path = tmp_path / "signals.json"
    path.write_text(json.dumps(records), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        load_signals(path)
