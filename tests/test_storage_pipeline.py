"""Storage (de-duplication, updates, run log) and the whole pipeline offline."""

from datetime import UTC, datetime

import pytest

from outbreak_collector.connectors.base import Connector
from outbreak_collector.models import (
    Alert,
    AlertKind,
    AlertStatus,
    GeoPrecision,
    Location,
    RawItem,
    SourceAuthority,
    SourceType,
)
from outbreak_collector.pipeline import HISTORICAL_AFTER_DAYS, Enricher, decide_status, run_collection
from outbreak_collector.storage import AlertRepository


@pytest.fixture
def repo():
    r = AlertRepository("sqlite:///:memory:")
    r.init_schema()
    return r


def make_alert(text="Two cases", disease="mers", h="h1"):
    return Alert(
        source="who_don",
        source_type=SourceType.OFFICIAL,
        source_authority=SourceAuthority.OFFICIAL_AGENCY,
        alert_kind=AlertKind.OUTBREAK_REPORT,
        source_item_id="2026-DON626",
        title="MERS – Qatar",
        url="https://example.org/don626",
        published_at=datetime(2026, 11, 13, tzinfo=UTC),
        raw_text=text,
        disease_id=disease,
        disease_name="MERS",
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
        for field in (
            "source",
            "source_authority",
            "alert_kind",
            "alert_level",
            "alert_level_scale",
            "disease_id",
            "country_code",
            "admin1",
            "city",
            "lat",
            "lon",
            "precision",
            "method",
            "location_basis",
            "coords_approximate",
            "published_at",
            "source_updated_at",
            "first_seen_at",
            "last_seen_at",
            "status",
            "status_reason",
            "ends_at",
            "listed_by_source",
            "url",
            "raw_text",
        ):
            assert field in row, field
        assert "confidence" not in row and "severity" not in row
        assert row["source_authority"] == "official_agency" and row["country_code"] == "QA"
        assert row["location_basis"] == "stated_by_source" and row["coords_approximate"] in (1, True)

    def test_old_database_is_detected(self, tmp_path):
        from sqlalchemy import create_engine
        from sqlalchemy import text as sql

        from outbreak_collector.storage.repository import SchemaVersionError

        url = f"sqlite:///{tmp_path / 'old.db'}"
        with create_engine(url).begin() as conn:
            conn.execute(sql("CREATE TABLE alerts (id INTEGER PRIMARY KEY)"))
        with pytest.raises(SchemaVersionError):
            AlertRepository(url).init_schema()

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
    listing_is_complete = True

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
    return RawItem(
        source="fake",
        source_item_id=title,
        title=title,
        url="https://example.org",
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
        text="Summary.",
        country_hints=list(hints),
    )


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

    def test_delisted_items_are_flagged_not_deleted(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        a, b = raw("Ebola in Kenya"), raw("Cholera in Kenya")
        run_collection([FakeConnector([a, b])], None, enricher, repo)
        report = run_collection([FakeConnector([a])], None, enricher, repo)[0]
        assert report.delisted == 1 and repo.count_alerts() == 2
        rows = {r["title"]: r for r in repo.flat_rows()}
        gone = rows["Cholera in Kenya"]
        assert gone["listed_by_source"] in (0, False)
        assert gone["status"] == "unknown" and "No longer listed" in gone["status_reason"]
        assert rows["Ebola in Kenya"]["listed_by_source"] in (1, True)

    def test_broken_listing_does_not_delist_everything(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        items = [raw(f"Ebola in Kenya {n}") for n in range(4)]
        run_collection([FakeConnector(items)], None, enricher, repo)
        report = run_collection([FakeConnector(items[:1])], None, enricher, repo)[0]
        assert report.delisted == 0  # 1 of 4 listed: looks like a broken page, not 3 outbreaks ending

    def test_reappearing_item_is_listed_again(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        a, b = raw("Ebola in Kenya"), raw("Cholera in Kenya")
        run_collection([FakeConnector([a, b])], None, enricher, repo)
        run_collection([FakeConnector([a])], None, enricher, repo)
        run_collection([FakeConnector([a, b])], None, enricher, repo)
        assert all(r["listed_by_source"] in (1, True) for r in repo.flat_rows())

    def test_failed_detail_page_is_retried_next_run(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)

        class Flaky(FakeConnector):
            fail_details = True

            def fetch_detail(self, http, item):
                if self.fail_details:
                    raise ConnectionError("429")
                return super().fetch_detail(http, item)

        conn = Flaky([raw()])
        first = run_collection([conn], None, enricher, repo)[0]
        assert first.deferred == 1 and repo.count_alerts() == 0
        conn.fail_details = False
        second = run_collection([conn], None, enricher, repo)[0]
        assert second.result.new == 1 and "Nairobi" in repo.flat_rows()[0]["raw_text"]

    def test_one_failing_source_does_not_stop_others(self, repo, diseases, resolver_no_ner):
        enricher = Enricher(diseases, resolver_no_ner)
        bad = FakeConnector([], fail=True)
        bad.name = "bad"
        good = FakeConnector([raw()])
        reports = run_collection([bad, good], http=None, enricher=enricher, repo=repo)
        assert [r.ok for r in reports] == [False, True]
        assert {s["source"]: s["status"] for s in repo.source_status()} == {"bad": "error", "fake": "ok"}


class TestStatus:
    NOW = datetime(2026, 11, 24, tzinfo=UTC)

    def test_source_status_wins(self):
        item = raw()
        item.status, item.status_reason = AlertStatus.CLOSED, "Marked 'Not active'"
        assert decide_status(item, self.NOW) == (AlertStatus.CLOSED, "Marked 'Not active'")

    def test_no_status_recent_is_unknown(self):
        assert decide_status(raw(), self.NOW)[0] is AlertStatus.UNKNOWN

    def test_no_status_old_is_historical(self):
        item = raw()
        item.published_at = datetime(2025, 1, 1, tzinfo=UTC)
        assert decide_status(item, self.NOW)[0] is AlertStatus.HISTORICAL
        assert HISTORICAL_AFTER_DAYS == 365

    def test_past_end_date_is_closed(self):
        item = raw()
        item.ends_at = datetime(2026, 11, 1, tzinfo=UTC)
        assert decide_status(item, self.NOW)[0] is AlertStatus.CLOSED

    def test_age_out_updates_stored_unknowns(self, repo):
        old = make_alert()
        old.published_at = datetime(2024, 1, 1, tzinfo=UTC)
        repo.upsert_alerts([old])
        assert repo.age_out(365, self.NOW) == 1
        assert repo.flat_rows()[0]["status"] == "historical"
