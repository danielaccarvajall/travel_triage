"""Each connector's parse() on a saved real response."""

from datetime import UTC, datetime

from conftest import json_fixture, read_fixture

from outbreak_collector.connectors.cdc_notices import CdcNoticesConnector, _country_list
from outbreak_collector.connectors.ecdc import EcdcConnector
from outbreak_collector.connectors.fcdo import FcdoConnector
from outbreak_collector.connectors.who_don import WhoDonConnector, countries_from_title
from outbreak_collector.models import RawItem


class TestWho:
    def test_parses_records(self):
        items = WhoDonConnector().parse(json_fixture("who_don.json"))
        assert len(items) == 6
        first = items[0]
        assert first.source == "who_don"
        assert first.title == "Influenza A(H5N1) - United States of America"
        assert first.url == "https://www.who.int/emergencies/disease-outbreak-news/item/2026-DON629"
        assert first.published_at == datetime(2026, 11, 24, 19, 0, tzinfo=UTC)
        assert first.country_hints == ["United States of America"]
        assert "<p>" not in first.text  # HTML stripped

    def test_title_with_several_countries(self):
        title = (
            "Ebola disease caused by Bundibugyo virus, Democratic Republic of the Congo, Kenya and Nigeria"
        )
        assert countries_from_title(title) == ["Democratic Republic of the Congo", "Kenya", "Nigeria"]

    def test_title_with_unspaced_dash(self):
        assert countries_from_title("Ebola disease caused by Bundibugyo virus- Kenya") == ["Kenya"]

    def test_title_without_country(self):
        assert countries_from_title("Global measles update") == []


class TestCdc:
    def test_parses_levels_and_dates(self):
        items = CdcNoticesConnector().parse(read_fixture("cdc_notices.html"))
        assert len(items) == 23
        by_title = {i.title: i for i in items}
        panama = by_title["Malaria in Panama"]
        assert panama.alert_level == "Level 2"
        assert panama.status.value == "active"
        assert panama.published_at.date().isoformat() == "2026-11-17"
        assert panama.country_hints == ["Panama"]
        assert panama.url == "https://wwwnc.cdc.gov/travel/notices/level2/malaria-panama"
        assert {i.alert_level for i in items} >= {"Level 1", "Level 2", "Level 4"}

    def test_updated_badge_sets_source_updated_at(self):
        items = CdcNoticesConnector().parse(read_fixture("cdc_notices.html"))
        dengue = next(i for i in items if i.title == "Global Dengue")
        assert dengue.extra["badge"] == "Updated"
        assert dengue.source_updated_at == dengue.published_at
        typhoid = next(i for i in items if "Typhoid" in i.title)
        assert typhoid.extra["badge"] == "New" and typhoid.source_updated_at is None

    def test_level_is_a_travel_advisory_not_patient_risk(self):
        c = CdcNoticesConnector()
        assert c.alert_kind.value == "travel_notice"
        assert "not the probability" in c.alert_level_scale
        assert c.listing_is_complete

    def test_global_notice_reads_country_list(self):
        items = CdcNoticesConnector().parse(read_fixture("cdc_notices.html"))
        dengue = next(i for i in items if i.title == "Global Dengue")
        assert "Colombia" in dengue.country_hints and "Peru" in dengue.country_hints
        assert not any(h.lower().startswith("including") for h in dengue.country_hints)

    def test_country_list_cuts_trailing_title(self):
        text = "Summary. Country List : Chad, Peru Global Dengue762"
        assert _country_list(text, "Global Dengue") == ["Chad", "Peru"]

    def test_detail_page_keeps_key_points_only(self):
        text = CdcNoticesConnector().parse_detail(read_fixture("cdc_detail_malaria_panama.html"))
        assert "Panama City" in text
        assert "Level 4 - Avoid All Travel" not in text
        assert "Clinician Information" not in text


class TestEcdc:
    def test_events_page(self):
        items = EcdcConnector().parse_events_page(read_fixture("ecdc_events.html"))
        assert len(items) == 10
        assert all(i.url.startswith("https://www.ecdc.europa.eu/en/public-health-events/") for i in items)
        assert all(i.published_at is not None for i in items)

    def test_event_id_is_the_event_code_and_badges_give_status(self):
        items = EcdcConnector().parse_events_page(read_fixture("ecdc_events.html"))
        dengue = next(i for i in items if "dengue" in i.title.lower())
        # URL ends with the update date; the id does not, so weekly updates update one alert
        assert dengue.url.endswith("/2026-11-20")
        assert dengue.source_item_id.endswith("/2026-evd-00017")
        assert dengue.status.value == "active"
        assert dengue.alert_level in ("Outbreaks", "Periodic monitoring")

    def test_feed_skips_weekly_digest(self):
        items = EcdcConnector().parse_feed(read_fixture("ecdc_feed_1310.xml"), 1310)
        assert items, "feed should yield items"
        assert not any("threats report" in i.title.lower() for i in items)

    def test_parse_deduplicates_across_inputs(self):
        page = read_fixture("ecdc_events.html")
        items = EcdcConnector().parse({"event_pages": [page, page], "feeds": {}})
        # 10 cards, but two are weekly updates of the same Ebola event -> one item, the newest
        assert len(items) == len({i.source_item_id for i in items}) == 9

    def test_detail_page_has_no_repeated_paragraphs(self):
        text = EcdcConnector().parse_detail(read_fixture("ecdc_event_detail.html"))
        assert "Italy (76 cases)" in text
        # The page repeats the latest summary; it must appear once. (Older weekly
        # updates further down are different paragraphs and are kept.)
        assert text.count("as at 18 November 2026, two countries") == 1


class TestFcdo:
    def test_one_item_per_country_change(self):
        items = FcdoConnector().parse(json_fixture("fcdo_index.json"))
        bahamas = next(i for i in items if i.country_hints == ["Bahamas"])
        assert "Ebola" in bahamas.text
        assert bahamas.source_item_id.startswith("/foreign-travel-advice/bahamas@")
        assert bahamas.url == "https://www.gov.uk/foreign-travel-advice/bahamas"

    def test_is_travel_advice_from_a_government(self):
        c = FcdoConnector()
        assert c.alert_kind.value == "travel_advice"
        assert c.source_authority.value == "government_advisory"
        assert c.delisted_status.value == "historical"

    def test_disease_mention_alone_is_not_an_outbreak(self):
        items = {i.country_hints[0]: i for i in FcdoConnector().parse(json_fixture("fcdo_index.json"))}
        c = FcdoConnector()
        # "New information about Ebola screening when arriving" -> kept
        assert c.accept(items["Bahamas"], ["ebola"])
        # generic review (real FCDO text, 24 Nov 2026) -> not an outbreak
        chad = RawItem(
            source="fcdo",
            source_item_id="chad",
            title="Chad travel advice",
            url="",
            published_at=None,
            country_hints=["Chad"],
            text="updated information about ... health risks you may face in Chad, including Dengue",
        )
        assert not c.accept(chad, ["dengue"])
        # no disease at all -> never
        assert not c.accept(items["Bahamas"], [])
