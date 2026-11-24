"""Live checks against the real source websites (run weekly, not on every PR).

The offline tests use saved responses, so they cannot notice a redesign of a
source's website. These tests fetch the live pages through the same polite
client as the collector and check that each connector still finds what it
expects. Run them with ``pytest -m live``.
"""

import re

import pytest

from outbreak_collector.config import load_settings
from outbreak_collector.connectors.cdc_notices import CdcNoticesConnector
from outbreak_collector.connectors.ecdc import EcdcConnector
from outbreak_collector.connectors.fcdo import FcdoConnector
from outbreak_collector.connectors.who_don import WhoDonConnector
from outbreak_collector.http import PoliteHttpClient
from outbreak_collector.models import AlertStatus

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def http():
    s = load_settings()
    return PoliteHttpClient(s.user_agent, s.http_timeout_s, s.min_delay_s, host_delays=s.host_delays)


def test_who_api_still_returns_reports(http):
    items = WhoDonConnector(max_items=10).collect(http)
    assert len(items) >= 5
    assert all(i.title and i.url.startswith("https://www.who.int/") for i in items)
    assert sum(i.published_at is not None for i in items) >= 5
    assert any(i.country_hints for i in items), "titles no longer contain a country"


def test_cdc_notices_page_still_parses(http):
    connector = CdcNoticesConnector()
    items = connector.collect(http)
    assert len(items) >= 5, "CDC notices page: almost nothing found, the HTML may have changed"
    assert all(re.fullmatch(r"Level [1-4]", i.alert_level or "") for i in items)
    assert all(i.status is AlertStatus.ACTIVE for i in items)
    assert sum(i.published_at is not None for i in items) >= len(items) * 0.8
    detail = connector.fetch_detail(http, items[0]).detail_text
    assert len(detail) > 50, "CDC notice page: no 'Key points' text found"


def test_ecdc_events_page_still_parses(http):
    connector = EcdcConnector(event_pages=1)
    items = connector.parse({"event_pages": [connector_page(http)], "feeds": {}})
    assert len(items) >= 10, "ECDC events page: few cards found, the HTML may have changed"
    assert sum(i.status is not None for i in items) >= len(items) * 0.8, "ECDC status badges missing"
    assert all(i.published_at is not None for i in items)


def connector_page(http):
    from outbreak_collector.connectors.ecdc import EVENTS_URL

    return http.get_text(EVENTS_URL)


def test_fcdo_index_still_lists_countries(http):
    items = FcdoConnector().collect(http)
    assert len(items) >= 150
    assert all(i.country_hints and i.source_updated_at for i in items)
