from test_data_integrity import flat_alert_row
from testing_input_length import test_named_entity_input_is_bounded as test_named_entity_input_is_bounded

from travel_triage.alerts import group_rows


def test_grouping_keeps_locations_with_their_report():
    nigeria = flat_alert_row(alert_id=1, country=("NG", "Nigeria"))
    kenya = flat_alert_row(alert_id=1, country=("KE", "Kenya"))
    separate_report = flat_alert_row(alert_id=2, country=("NG", "Nigeria"))

    first, second = group_rows([nigeria, separate_report, kenya])

    assert (first.alert_id, second.alert_id) == (1, 2)
    assert [place.country_code for place in first.places] == ["NG", "KE"]
    assert [place.country_code for place in second.places] == ["NG"]
