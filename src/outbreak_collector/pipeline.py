"""Glue: run connectors, enrich their items, store the alerts.

    for each source:
        RawItems  = connector.collect()                 (network)
        Alerts    = enrich(RawItems)                    (disease + places)
        repo.upsert(Alerts); repo.record_run(source)    (database)

A failing source is logged and recorded in ``source_runs`` with its error, and
the other sources still run. One broken website must not stop the whole update.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from dataclasses import dataclass, field

from .connectors.base import Connector
from .enrich.diseases import DiseaseMatcher
from .enrich.geo import GeoResolver
from .http import PoliteHttpClient
from .models import Alert, RawItem
from .storage import AlertRepository, UpsertResult

log = logging.getLogger(__name__)


class Enricher:
    """Turns one RawItem into zero or more Alerts (one per disease)."""

    def __init__(self, diseases: DiseaseMatcher, geo: GeoResolver):
        self.diseases = diseases
        self.geo = geo

    def enrich(self, item: RawItem, connector: Connector) -> list[Alert]:
        body = item.full_text
        matched = self.diseases.match(item.title, body)
        if not matched and not connector.keep_unmatched:
            return []
        locations = self.geo.resolve(item.title, body, item.country_hints)
        targets = matched or [None]
        return [
            Alert(
                source=item.source,
                source_type=connector.source_type,
                source_item_id=item.source_item_id,
                title=item.title,
                url=item.url,
                published_at=item.published_at,
                raw_text=body,
                disease_id=d.id if d else None,
                disease_name=d.name if d else None,
                severity=item.severity,
                locations=locations,
                content_hash=item.content_hash,
            )
            for d in targets
        ]


@dataclass
class SourceReport:
    source: str
    ok: bool
    items: int = 0
    skipped_unchanged: int = 0
    details_fetched: int = 0
    deferred: int = 0
    alerts: int = 0
    result: UpsertResult = field(default_factory=UpsertResult)
    error: str | None = None


def run_collection(
    connectors: list[Connector],
    http: PoliteHttpClient,
    enricher: Enricher,
    repo: AlertRepository,
    refresh: bool = False,
    max_details: int = 40,
) -> list[SourceReport]:
    """Collect every connector; return one report per source.

    Items already stored with the same ``content_hash`` are skipped (nothing
    changed at the source), unless ``refresh`` is set, e.g. after improving the
    disease aliases or the geo rules and wanting to re-process everything.
    """
    reports = []
    for connector in connectors:
        log.info("Collecting %s", connector.name)
        report = SourceReport(connector.name, ok=False)
        try:
            items = connector.collect(http)
            report.items = len(items)
            known = {} if refresh else repo.known_items(connector.name)
            todo = [i for i in items if known.get(i.source_item_id) != i.content_hash]
            report.skipped_unchanged = len(items) - len(todo)

            # Sources with detail pages: read at most ``max_details`` per run.
            # The rest are *deferred* (not stored yet) and picked up next run,
            # so the first run stays short and every item still gets its
            # detail page eventually. Newest first, so recent alerts come first.
            if connector.has_details and len(todo) > max_details:
                todo.sort(key=lambda i: i.published_at or datetime.min.replace(tzinfo=timezone.utc),
                          reverse=True)
                report.deferred = len(todo) - max_details
                todo = todo[:max_details]

            found: list[Alert] = []
            for item in todo:
                if connector.has_details:
                    try:
                        connector.fetch_detail(http, item)
                        report.details_fetched += 1
                    except Exception as exc:  # noqa: BLE001 - the list text is still usable
                        log.warning("Detail page failed for %s: %s", item.url, exc)
                found.extend(enricher.enrich(item, connector))

            report.result = repo.upsert_alerts(found)
            report.alerts = len(found)
            report.ok = True
            repo.record_run(connector.name, ok=True, items_fetched=len(items), result=report.result)
            log.info("%s: %d items (%d unchanged, %d deferred) -> %d alerts (%d new, %d updated)",
                     connector.name, len(items), report.skipped_unchanged, report.deferred, len(found),
                     report.result.new, report.result.updated)
        except Exception as exc:  # noqa: BLE001 - keep other sources running
            log.exception("Source %s failed", connector.name)
            report.error = f"{type(exc).__name__}: {exc}"[:1000]
            repo.record_run(connector.name, ok=False, error=report.error)
        reports.append(report)
    return reports
