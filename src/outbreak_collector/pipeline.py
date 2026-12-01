"""Glue: run connectors, enrich their items, store the alerts.

    for each source:
        RawItems  = connector.collect()                 (network)
        Alerts    = enrich(RawItems)                    (disease + places + status)
        repo.upsert(Alerts)                             (database)
        repo.mark_seen / mark_delisted                  (validity bookkeeping)
        repo.record_run(source)

A failing source is logged and recorded in ``source_runs`` with its error, and
the other sources still run. One broken website must not stop the whole update.

Validity (is this alert still current?)
---------------------------------------
* If the source states a status (CDC lists only current notices; ECDC marks
  events "Active"/"Not active"), we use it, with the reason.
* Otherwise the status is ``unknown``; it becomes ``historical`` once the
  report is more than ``HISTORICAL_AFTER_DAYS`` old.
* ``last_seen_at`` records the last run in which the source still listed it.
* An item that disappears from a *complete* listing is never deleted. It is
  flagged ``listed_by_source = false`` and gets the connector's
  ``delisted_status`` (CDC: ``unknown``; FCDO: ``historical`` = superseded).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from .connectors.base import Connector
from .enrich.diseases import DiseaseMatcher
from .enrich.geo import GeoResolver
from .http import PoliteHttpClient
from .models import Alert, AlertStatus, RawItem
from .storage import AlertRepository, UpsertResult

log = logging.getLogger(__name__)

#: A report with no status from its source is considered historical after this.
HISTORICAL_AFTER_DAYS = 365

#: If a "complete" listing suddenly shows less than this share of the items it
#: listed last time, we assume the page changed or broke, not that most alerts
#: ended at once, and we do not mark anything as delisted.
MIN_LISTED_SHARE = 0.5


def decide_status(item: RawItem, now: datetime) -> tuple[AlertStatus, str]:
    if item.status is not None:
        return item.status, item.status_reason or "Status stated by the source."
    if item.ends_at is not None and item.ends_at < now:
        return AlertStatus.CLOSED, "End date stated by the source has passed."
    ref = item.source_updated_at or item.published_at
    if ref is not None and now - ref > timedelta(days=HISTORICAL_AFTER_DAYS):
        return AlertStatus.HISTORICAL, (
            f"The source gives no status and the report is more than {HISTORICAL_AFTER_DAYS} days old."
        )
    return AlertStatus.UNKNOWN, "The source does not state whether this is still active."


class Enricher:
    """Turns one RawItem into zero or more Alerts (one per disease)."""

    def __init__(self, diseases: DiseaseMatcher, geo: GeoResolver):
        self.diseases = diseases
        self.geo = geo

    def enrich(self, item: RawItem, connector: Connector, now: datetime | None = None) -> list[Alert]:
        now = now or datetime.now(UTC)
        body = item.full_text
        disease_title, disease_body = connector.disease_match_inputs(item)
        matched = self.diseases.match_report(disease_title, disease_body)
        if not connector.accept(item, [d.id for d in matched]):
            return []
        geo_title, geo_body, geo_hints = connector.geo_match_inputs(item)
        if connector.strict_country_hints:
            if not geo_hints or any(self.geo.gaz.country_code(hint) is None for hint in geo_hints):
                log.warning(
                    "Unresolved structured location for %s: %s",
                    item.source_item_id,
                    geo_hints,
                )
                return []

        locations = self.geo.resolve(geo_title, geo_body, geo_hints)

        if connector.strict_country_hints and not locations:
            return []
        status, reason = decide_status(item, now)
        targets = matched or [None]
        return [
            Alert(
                source=item.source,
                source_type=connector.source_type,
                source_authority=connector.source_authority,
                alert_kind=connector.alert_kind,
                source_item_id=item.source_item_id,
                title=item.title,
                url=item.url,
                published_at=item.published_at,
                raw_text=body,
                disease_id=d.id if d else None,
                disease_name=d.name if d else None,
                alert_level=item.alert_level,
                alert_level_scale=connector.alert_level_scale if item.alert_level else None,
                source_updated_at=item.source_updated_at,
                status=status,
                status_reason=reason,
                ends_at=item.ends_at,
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
    delisted: int = 0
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
                todo.sort(key=lambda i: i.published_at or datetime.min.replace(tzinfo=UTC), reverse=True)
                report.deferred = len(todo) - max_details
                todo = todo[:max_details]

            found: list[Alert] = []
            for item in todo:
                if connector.has_details:
                    try:
                        connector.fetch_detail(http, item)
                        report.details_fetched += 1
                    except Exception as exc:  # noqa: BLE001
                        # Not stored this run, so it is retried (with its detail page) next run.
                        log.warning("Detail page failed for %s (%s); deferred to next run", item.url, exc)
                        report.deferred += 1
                        continue
                found.extend(enricher.enrich(item, connector))

            now = datetime.now(UTC)
            report.result = repo.upsert_alerts(found, now=now)
            report.alerts = len(found)

            # Validity bookkeeping for everything the source listed this run.
            # (mark_seen only touches stored rows, so deferred items are unaffected.)
            listed_ids = {i.source_item_id for i in items}
            repo.mark_seen(connector.name, listed_ids, now)
            if connector.listing_is_complete:
                previously = repo.count_listed(connector.name)
                if items and (previously == 0 or len(listed_ids) >= MIN_LISTED_SHARE * previously):
                    report.delisted = repo.mark_delisted(
                        connector.name, listed_ids, connector.delisted_status, connector.delisted_reason, now
                    )
                else:
                    log.warning(
                        "%s listed %d items (previously %d); not marking anything delisted",
                        connector.name,
                        len(listed_ids),
                        previously,
                    )
            repo.age_out(HISTORICAL_AFTER_DAYS, now)
            report.ok = True
            repo.record_run(connector.name, ok=True, items_fetched=len(items), result=report.result)
            log.info(
                "%s: %d items (%d unchanged, %d deferred) -> %d alerts (%d new, %d updated, "
                "%d no longer listed)",
                connector.name,
                len(items),
                report.skipped_unchanged,
                report.deferred,
                len(found),
                report.result.new,
                report.result.updated,
                report.delisted,
            )
        except Exception as exc:  # noqa: BLE001 - keep other sources running
            log.exception("Source %s failed", connector.name)
            report.error = f"{type(exc).__name__}: {exc}"[:1000]
            repo.record_run(connector.name, ok=False, error=report.error)
        reports.append(report)
    return reports
