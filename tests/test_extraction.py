from datetime import UTC, datetime

import pytest
from test_storage_pipeline import FakeConnector, raw

from outbreak_collector.enrich.geo import Gazetteer, GeoResolver
from outbreak_collector.models import AlertStatus
from outbreak_collector.pipeline import Enricher

NOW = datetime(2026, 11, 29, tzinfo=UTC)


@pytest.fixture(scope="module")
def enricher(diseases):
    countries = {
        "NG": "Nigeria",
        "KE": "Kenya",
        "DE": "Germany",
        "CD": "Democratic Republic of the Congo",
        "FR": "France",
    }
    return Enricher(diseases, GeoResolver(Gazetteer(countries, [], [])))


@pytest.mark.parametrize(
    ("title", "disease_ids", "country_code"),
    [
        ("A cholera outbreak has been confirmed in Nigeria.", {"cholera"}, "NG"),
        ("Kenya reports 120 new malaria cases.", {"malaria_pf", "malaria_pv"}, "KE"),
        ("Germany confirms an outbreak of measles.", {"measles"}, "DE"),
        ("An outbreak of Ebola has been confirmed in the Democratic Republic of the Congo.", {"ebola"}, "CD"),
    ],
)
def test_extraction(enricher, title, disease_ids, country_code):
    alerts = enricher.enrich(raw(title, hints=()), FakeConnector([]), now=NOW)

    assert len(alerts) == len(disease_ids)
    assert {alert.disease_id for alert in alerts} == disease_ids
    for alert in alerts:
        (location,) = alert.locations
        assert (location.country_code, location.method) == (country_code, "title")
        assert alert.status is AlertStatus.UNKNOWN


@pytest.mark.parametrize(
    ("title", "country_code"),
    [
        ("Les autorités françaises ont confirmé une épidémie de rougeole en France.", "FR"),
        ("In Deutschland wurde ein Masernausbruch bestätigt.", None),
    ],
)
def test_unrecognised_disease_terms_keep_report(enricher, title, country_code):
    (alert,) = enricher.enrich(raw(title, hints=()), FakeConnector([]), now=NOW)

    assert (alert.disease_id, alert.disease_name) == (None, None)
    assert [location.country_code for location in alert.locations] == ([country_code] if country_code else [])


@pytest.mark.parametrize(
    ("title", "disease_ids"),
    [
        ("No Ebola cases have been reported in Germany.", {None}),
        ("A hypothetical cholera outbreak was simulated.", {None}),
        ("The 2014 Ebola outbreak has ended.", {"ebola"}),
        ("Researchers are developing a malaria vaccine.", {"malaria_pf", "malaria_pv"}),
        ("Officials have ruled out a suspected case of Ebola.", {None}),
        ("No Ebola cases were reported, but cholera cases were confirmed in Germany.", {"cholera"}),
        ("The country is preparing for a possible pandemic.", {None}),
    ],
)
def test_prose_alone_does_not_set_alert_status(enricher, title, disease_ids):
    item = raw(title, hints=())
    alerts = enricher.enrich(item, FakeConnector([]), now=NOW)

    assert {alert.disease_id for alert in alerts} == disease_ids
    assert {alert.status for alert in alerts} == {AlertStatus.UNKNOWN}
