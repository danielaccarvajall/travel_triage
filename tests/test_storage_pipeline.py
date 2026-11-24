"""Storage (de-duplication, updates, run log) and the whole pipeline offline."""

from datetime import datetime, timezone

import pytest

from outbreak_collector.connectors.base import Connector
from outbreak_collector.models import Alert, GeoPrecision, Location, RawItem, SourceType
from outbreak_collector.pipeline import Enricher, run_collection
from outbreak_collector.storage import AlertRepository


@pytest.fixture
def repo():
    r = AlertRepository("sqlite:///:memory:")
    r.init_schema()
    return r


def make_alert(text="Two cases", disease="mers", h="h1"):
    return Alert(
        source="who_don", source_type=SourceType.OFFICIAL, source_item_id="2026-DON626",
        title="MERS – Qatar", url="https://example.org/don626",
        published_at=datetime(2026, 11, 13, tzinfo=timezone.utc), raw_text=text,
        disease_id=disease, disease_name="MERS",
        locations=[Location("QA", "Qatar", None, None, 25.3, 51.5, GeoPrecision.COUNTRY, "source_field")],
        content_hash=h,
    )


class TestRepository:
    def test_insert_then_dedupe(self, repo):
        assert repo.upsert_alerts([make_alert()]).new == 1
        again = repo.upsert_alerts([make_alert()])
        assert (again.new, again.updated, again.unchanged) == (0, 0, 1)
        assert repo.count_alerts() == 1

    def test_changed_content_updates_row(self, repo):
        repo.upsert_alerts([make_alert()])
        res = repo.upsert_alerts([make_alert(text="Three cases", h="h2")])
        assert res.updated == 1 and repo.count_alerts() == 1
        rows = repo.flat_rows()
        assert len(rows) == 1 and rows[0]["raw_text"] == "Three cases"

    def test_disease_no_longer_mentioned_is_removed(self, repo):
        repo.upsert_alerts([make_alert(disease="mers"), make_alert(disease="h5n1")])
        res = repo.upsert_alerts([make_alert(disease="mers", h="h2")])
        assert res.removed == 1 and repo.count_alerts() == 1

    def test_flat_view_has_dashboard_fields(self, repo):
        repo.upsert_alerts([make_alert()])
        row = repo.flat_rows()[0]
        for field in ("source", "confidence", "disease_id", "country_code", "admin1", "city",
                      "lat", "lon", "precision", "published_at", "url", "raw_text"):
            assert field in row
        assert row["confidence"] == "high" and row["country_code"] == "QA"

    def test_run_log(self, repo):
        repo.record_run("who_don", ok=True, items_fetched=5)
        repo.record_run("who_don", ok=False, error="timeout")
        status = repo.source_status()[0]
        assert status["status"] == "error" and status["error"] == "timeout"
        assert status["last_success_at"] is not None  # kept from the earlier success

    def test_stats(self, repo):
        repo.upsert_alerts([make_alert(), make_alert(disease=None)])
        stats = repo.stats()
        assert stats["alerts"] == 2
        assert stats["alerts_by_best_precision"] == {"country": 2}


class FakeConnector(Connector):
    name = "fake"
    label = "Fake"
    has_details = True

    def __init__(self, items, fail=False):
        self.items, self.fail, self.detail_calls = items, fail, 0

    def fetch(self, http):
        if self.fail:
            raise ConnectionError("site down")
        return self.items

    def parse(self, payload):
        return [RawItem(**vars(i)) for i in payload]  # fresh copies each run

    def fetch_detail(self, http, item):
        self.detail_calls += 1
        item.detail_text = "Cases were reported in Nairobi."
        return item


def raw(title="Ebola in Kenya", hints=("Kenya",)):
    return RawItem(source="fake", source_item_id=title, title=title, url="https://example.org",
                   published_at=datetime(2026, 11, 1, tzinfo=timezone.utc), text="Summary.",
                   country_hints=list(hints))


class TestPipeline:
    def test_end_to_end_and_skip_unchanged(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        conn = FakeConnector([raw(), raw("Weekly bulletin", ())])
        first = run_collection([conn], http=None, enricher=enricher, repo=repo)[0]
        assert first.ok and first.result.new == 2 and conn.detail_calls == 2

        row = next(r for r in repo.flat_rows() if r["disease_id"] == "ebola")
        assert row["country_code"] == "KE" and "Nairobi" in row["raw_text"]

        second = run_collection([conn], http=None, enricher=enricher, repo=repo)[0]
        assert second.skipped_unchanged == 2 and conn.detail_calls == 2  # no re-crawl

    def test_detail_cap_defers_rest_to_next_run(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        conn = FakeConnector([raw(f"Ebola in Kenya {n}") for n in range(5)])
        first = run_collection([conn], None, enricher, repo, max_details=3)[0]
        assert (first.details_fetched, first.deferred, repo.count_alerts()) == (3, 2, 3)
        second = run_collection([conn], None, enricher, repo, max_details=3)[0]
        assert (second.skipped_unchanged, second.details_fetched, repo.count_alerts()) == (3, 2, 5)

    def test_one_failing_source_does_not_stop_others(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        bad = FakeConnector([], fail=True)
        bad.name = "bad"
        good = FakeConnector([raw()])
        reports = run_collection([bad, good], http=None, enricher=enricher, repo=repo)
        assert [r.ok for r in reports] == [False, True]
        assert {s["source"]: s["status"] for s in repo.source_status()} == {"bad": "error", "fake": "ok"}
