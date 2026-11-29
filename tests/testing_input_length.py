from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from outbreak_collector.enrich.geo import GeoResolver


@pytest.mark.parametrize("n", [0, 5_999, 6_000, 6_001, 100_000, 1_000_000])
def test_named_entity_input_is_bounded(gazetteer, n):
    text = ("0123456789" * (n // 10 + 1))[:n]
    nlp = Mock(return_value=SimpleNamespace(ents=[]))
    resolver = GeoResolver(gazetteer, nlp=nlp)

    assert resolver.place_names(text) == []

    if n == 0:
        nlp.assert_not_called()
    else:
        nlp.assert_called_once_with(text[:6_000])
