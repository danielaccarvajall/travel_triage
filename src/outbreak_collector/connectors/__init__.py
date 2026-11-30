"""Registry of available connectors.

To add a source: write a Connector subclass and add one line to ``build_connectors``.
"""

from __future__ import annotations

from ..config import Settings
from .base import Connector
from .cdc_notices import CdcNoticesConnector
from .ecdc import EcdcConnector
from .fcdo import FcdoConnector
from .nathnac import NathnacConnector
from .paho import PahoConnector
from .ukhsa import UkhsaConnector
from .who_don import WhoDonConnector


def build_connectors(settings: Settings) -> dict[str, Connector]:
    connectors: list[Connector] = [
        WhoDonConnector(max_items=settings.who_max_items),
        CdcNoticesConnector(),
        EcdcConnector(event_pages=settings.ecdc_event_pages),
        FcdoConnector(),
        UkhsaConnector(backfill_weeks=12),
        NathnacConnector(),
        PahoConnector(),
    ]
    return {c.name: c for c in connectors}


__all__ = ["Connector", "build_connectors"]
