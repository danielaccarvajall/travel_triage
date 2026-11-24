"""Storage layer.

The rest of the code only talks to ``AlertRepository``; it never writes SQL.
The repository uses SQLAlchemy Core, which generates the right SQL dialect for
the database in ``TT_DATABASE_URL``. SQLite today; PostgreSQL later by
changing that one URL (and ``pip install .[postgres]``), with no code change.

Tables
------
alerts            one row per (source item, disease); ``alert_key`` is unique.
                  Carries provenance (source_authority, alert_kind, alert_level)
                  and validity (status, dates, listed_by_source).
alert_locations   one row per place of an alert (an alert can have many)
source_runs       one row per source: last attempt, last success, counts, error
schema_meta       the schema version, so an old database is detected, not misread
alerts_flat       a VIEW joining both: exactly the flat record the dashboard
                  needs (source, authority, kind, level, disease, country, region, city,
                  lat, lon, date, url...)

De-duplication
--------------
* Same report fetched again -> same ``alert_key`` -> no new row. If the source
  edited it (``content_hash`` changed) we update the row and its locations and
  set ``updated_at``.
* Alerts are never deleted because a source stopped listing them; they are
  flagged instead (``listed_by_source``, ``status``). The only deletion is a
  correction of *our own* tagging: if an edited report no longer names a
  disease, the alert for that disease is removed.
* ``event_key`` (disease + country) lets the dashboard group the *same
  outbreak* reported by different agencies, without deleting any of them:
  each agency's report stays as evidence with its own authority and level.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    func,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine

from ..models import Alert

#: Bump when the tables change. The database is derived data (it can always be
#: rebuilt by re-running the collector), so on a mismatch we stop with a clear
#: message instead of migrating.
SCHEMA_VERSION = 2

metadata = MetaData()

alerts = Table(
    "alerts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("alert_key", String(40), nullable=False, unique=True),
    Column("content_hash", String(40), nullable=False),
    Column("source", String(40), nullable=False, index=True),
    Column("source_type", String(20), nullable=False),
    Column("source_authority", String(30), nullable=False),
    Column("alert_kind", String(30), nullable=False),
    Column("source_item_id", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("published_at", DateTime(timezone=True), index=True),
    Column("disease_id", String(40), index=True),
    Column("disease_name", Text),
    Column("alert_level", String(40)),
    Column("alert_level_scale", Text),
    Column("event_key", String(80), index=True),
    Column("best_precision", String(10)),
    Column("raw_text", Text),
    # validity
    Column("source_updated_at", DateTime(timezone=True)),  # last change according to the source
    Column("status", String(12), nullable=False, index=True),
    Column("status_reason", Text),
    Column("ends_at", DateTime(timezone=True)),
    Column("listed_by_source", Boolean, nullable=False, default=True),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),  # first run that saw it
    Column("last_seen_at", DateTime(timezone=True), nullable=False),  # last run the source listed it
    Column("updated_at", DateTime(timezone=True), nullable=False),  # last time we changed the row
)

alert_locations = Table(
    "alert_locations",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("alert_id", Integer, ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("country_code", String(2), index=True),
    Column("country_name", Text),
    Column("admin1", Text),
    Column("city", Text),
    Column("lat", Float),
    Column("lon", Float),
    Column("precision", String(10), nullable=False),
    Column("method", String(20)),
    Column("location_basis", String(20)),  # stated_by_source | found_in_text | none
    Column("coords_approximate", Boolean),  # True for region/country centroids
    Column("geonames_id", Integer),
    UniqueConstraint("alert_id", "country_code", "admin1", "city", name="uq_alert_place"),
)

source_runs = Table(
    "source_runs",
    metadata,
    Column("source", String(40), primary_key=True),
    Column("last_attempt_at", DateTime(timezone=True)),
    Column("last_success_at", DateTime(timezone=True)),
    Column("status", String(10)),
    Column("items_fetched", Integer),
    Column("alerts_new", Integer),
    Column("alerts_updated", Integer),
    Column("error", Text),
)

schema_meta = Table(
    "schema_meta",
    metadata,
    Column("key", String(40), primary_key=True),
    Column("value", String(40), nullable=False),
)


class SchemaVersionError(RuntimeError):
    pass


FLAT_VIEW_SQL = """
CREATE VIEW IF NOT EXISTS alerts_flat AS
SELECT a.id AS alert_id, a.source, a.source_type, a.source_authority, a.alert_kind,
       a.disease_id, a.disease_name, a.alert_level, a.alert_level_scale,
       l.country_code, l.country_name, l.admin1, l.city, l.lat, l.lon,
       l.precision, l.method, l.location_basis, l.coords_approximate,
       a.published_at, a.source_updated_at, a.first_seen_at, a.last_seen_at,
       a.status, a.status_reason, a.ends_at, a.listed_by_source,
       a.url, a.title, a.event_key, a.raw_text
FROM alerts a LEFT JOIN alert_locations l ON l.alert_id = a.id
"""


def _chunks(seq: list, size: int):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class UpsertResult:
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0


class AlertRepository:
    def __init__(self, url_or_engine: str | Engine):
        self.engine = (
            create_engine(url_or_engine, future=True) if isinstance(url_or_engine, str) else url_or_engine
        )

    def init_schema(self) -> None:
        existing = set(inspect(self.engine).get_table_names())
        if "alerts" in existing:
            version = None
            if "schema_meta" in existing:
                with self.engine.connect() as conn:
                    version = conn.execute(
                        select(schema_meta.c.value).where(schema_meta.c.key == "version")
                    ).scalar()
            if version != str(SCHEMA_VERSION):
                raise SchemaVersionError(
                    f"Database schema is version {version or 1}, code expects {SCHEMA_VERSION}. "
                    "The database is rebuilt from the sources: delete it (e.g. data/alerts.db) "
                    "and run `collect` again."
                )
        metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            if conn.execute(select(schema_meta.c.key)).first() is None:
                conn.execute(insert(schema_meta).values(key="version", value=str(SCHEMA_VERSION)))
        view_sql = FLAT_VIEW_SQL
        if self.engine.dialect.name == "postgresql":
            view_sql = view_sql.replace("CREATE VIEW IF NOT EXISTS", "CREATE OR REPLACE VIEW")
        with self.engine.begin() as conn:
            conn.execute(text(view_sql))

    # -- writes ----------------------------------------------------------
    def upsert_alerts(self, items: list[Alert], now: datetime | None = None) -> UpsertResult:
        result = UpsertResult()
        now = now or _now()
        with self.engine.begin() as conn:  # one transaction per batch
            for alert in items:
                row = conn.execute(
                    select(alerts.c.id, alerts.c.content_hash).where(alerts.c.alert_key == alert.alert_key)
                ).first()
                values = self._alert_values(alert)
                if row is None:
                    alert_id = conn.execute(
                        insert(alerts).values(**values, first_seen_at=now, last_seen_at=now, updated_at=now)
                    ).inserted_primary_key[0]
                    result.new += 1
                elif row.content_hash != alert.content_hash:
                    alert_id = row.id
                    conn.execute(
                        update(alerts)
                        .where(alerts.c.id == alert_id)
                        .values(**values, last_seen_at=now, updated_at=now)
                    )
                    conn.execute(delete(alert_locations).where(alert_locations.c.alert_id == alert_id))
                    result.updated += 1
                else:
                    result.unchanged += 1
                    continue
                for loc in alert.locations:
                    conn.execute(
                        insert(alert_locations).values(
                            alert_id=alert_id,
                            country_code=loc.country_code,
                            country_name=loc.country_name,
                            admin1=loc.admin1,
                            city=loc.city,
                            lat=loc.lat,
                            lon=loc.lon,
                            precision=loc.precision.value,
                            method=loc.method,
                            location_basis=loc.location_basis,
                            coords_approximate=loc.coords_approximate,
                            geonames_id=loc.geonames_id,
                        )
                    )
            result.removed = self._remove_stale(conn, items)
        return result

    @staticmethod
    def _remove_stale(conn, items: list[Alert]) -> int:
        """If a re-processed report no longer mentions a disease, drop that alert.

        Example: a report first tagged "dengue" and "zika" is edited to only
        mention dengue. Without this, the old "zika" row would stay forever.
        """
        keep: dict[tuple[str, str], set[str]] = {}
        for a in items:
            keep.setdefault((a.source, a.source_item_id), set()).add(a.alert_key)
        removed = 0
        for (source, item_id), keys in keep.items():
            stale = (
                conn.execute(
                    select(alerts.c.id).where(
                        alerts.c.source == source,
                        alerts.c.source_item_id == item_id,
                        alerts.c.alert_key.not_in(keys),
                    )
                )
                .scalars()
                .all()
            )
            if stale:
                conn.execute(delete(alert_locations).where(alert_locations.c.alert_id.in_(stale)))
                conn.execute(delete(alerts).where(alerts.c.id.in_(stale)))
                removed += len(stale)
        return removed

    @staticmethod
    def _alert_values(alert: Alert) -> dict:
        primary_country = next((loc.country_code for loc in alert.locations if loc.country_code), None)
        return dict(
            alert_key=alert.alert_key,
            content_hash=alert.content_hash,
            source=alert.source,
            source_type=alert.source_type.value,
            source_authority=alert.source_authority.value,
            alert_kind=alert.alert_kind.value,
            source_item_id=alert.source_item_id,
            title=alert.title,
            url=alert.url,
            published_at=alert.published_at,
            disease_id=alert.disease_id,
            disease_name=alert.disease_name,
            alert_level=alert.alert_level,
            alert_level_scale=alert.alert_level_scale,
            source_updated_at=alert.source_updated_at,
            status=alert.status.value,
            status_reason=alert.status_reason,
            ends_at=alert.ends_at,
            listed_by_source=True,
            event_key=f"{alert.disease_id or 'unknown'}:{primary_country or '??'}",
            best_precision=alert.best_precision.value,
            raw_text=alert.raw_text,
        )

    # -- validity bookkeeping ---------------------------------------------
    def mark_seen(self, source: str, item_ids: set[str], now: datetime) -> None:
        """The source listed these items in this run."""
        if not item_ids:
            return
        with self.engine.begin() as conn:
            for chunk in _chunks(sorted(item_ids), 500):
                conn.execute(
                    update(alerts)
                    .where(alerts.c.source == source, alerts.c.source_item_id.in_(chunk))
                    .values(last_seen_at=now, listed_by_source=True)
                )

    def count_listed(self, source: str) -> int:
        """Distinct items of ``source`` currently flagged as listed."""
        with self.engine.connect() as conn:
            return conn.execute(
                select(func.count(func.distinct(alerts.c.source_item_id))).where(
                    alerts.c.source == source, alerts.c.listed_by_source.is_(True)
                )
            ).scalar_one()

    def mark_delisted(self, source: str, listed_ids: set[str], status, reason: str, now: datetime) -> int:
        """Flag (never delete) items a complete listing no longer shows.

        A "closed" status set by the source itself is kept; otherwise the
        connector's ``delisted_status`` applies.
        """
        with self.engine.begin() as conn:
            ids = conn.execute(
                select(alerts.c.id, alerts.c.source_item_id, alerts.c.status).where(
                    alerts.c.source == source, alerts.c.listed_by_source.is_(True)
                )
            ).all()
            gone = [r for r in ids if r.source_item_id not in listed_ids]
            for r in gone:
                values = dict(listed_by_source=False, updated_at=now)
                if r.status != "closed":
                    values.update(status=status.value, status_reason=f"{reason} (last listed {now:%Y-%m-%d})")
                conn.execute(update(alerts).where(alerts.c.id == r.id).values(**values))
            return len({r.source_item_id for r in gone})

    def age_out(self, days: int, now: datetime) -> int:
        """Reports with no status from the source become historical after ``days``."""
        cutoff = now - timedelta(days=days)
        ref = func.coalesce(alerts.c.source_updated_at, alerts.c.published_at)
        with self.engine.begin() as conn:
            return conn.execute(
                update(alerts)
                .where(alerts.c.status == "unknown", ref < cutoff)
                .values(
                    status="historical",
                    updated_at=now,
                    status_reason=(
                        f"The source gives no status and the report is more than {days} days old."
                    ),
                )
            ).rowcount

    def record_run(
        self,
        source: str,
        ok: bool,
        items_fetched: int = 0,
        result: UpsertResult | None = None,
        error: str | None = None,
    ) -> None:
        now = _now()
        values = dict(
            last_attempt_at=now,
            status="ok" if ok else "error",
            items_fetched=items_fetched,
            alerts_new=result.new if result else 0,
            alerts_updated=result.updated if result else 0,
            error=error,
        )
        if ok:
            values["last_success_at"] = now
        with self.engine.begin() as conn:
            exists = conn.execute(select(source_runs.c.source).where(source_runs.c.source == source)).first()
            if exists:
                conn.execute(update(source_runs).where(source_runs.c.source == source).values(**values))
            else:
                conn.execute(insert(source_runs).values(source=source, **values))

    # -- reads -----------------------------------------------------------
    def known_items(self, source: str) -> dict[str, str]:
        """{source_item_id: content_hash} of everything stored for a source."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(alerts.c.source_item_id, alerts.c.content_hash).where(alerts.c.source == source)
            )
            return {r.source_item_id: r.content_hash for r in rows}

    def source_status(self) -> list[dict]:
        with self.engine.connect() as conn:
            return [
                dict(r._mapping) for r in conn.execute(select(source_runs).order_by(source_runs.c.source))
            ]

    def count_alerts(self) -> int:
        with self.engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(alerts)).scalar_one()

    def stats(self) -> dict:
        """Counts used by the CLI ``stats`` command and the run report."""
        with self.engine.connect() as conn:
            by_source = dict(
                conn.execute(select(alerts.c.source, func.count()).group_by(alerts.c.source)).all()
            )
            by_precision = dict(
                conn.execute(
                    select(alerts.c.best_precision, func.count()).group_by(alerts.c.best_precision)
                ).all()
            )
            loc_precision = dict(
                conn.execute(
                    select(alert_locations.c.precision, func.count()).group_by(alert_locations.c.precision)
                ).all()
            )
            by_disease = dict(
                conn.execute(
                    select(alerts.c.disease_id, func.count())
                    .group_by(alerts.c.disease_id)
                    .order_by(func.count().desc())
                ).all()
            )
            by_status = dict(
                conn.execute(select(alerts.c.status, func.count()).group_by(alerts.c.status)).all()
            )
            by_kind = dict(
                conn.execute(select(alerts.c.alert_kind, func.count()).group_by(alerts.c.alert_kind)).all()
            )
            loc_basis = dict(
                conn.execute(
                    select(alert_locations.c.location_basis, func.count()).group_by(
                        alert_locations.c.location_basis
                    )
                ).all()
            )
            total = conn.execute(select(func.count()).select_from(alerts)).scalar_one()
            n_locations = conn.execute(select(func.count()).select_from(alert_locations)).scalar_one()
        return {
            "alerts": total,
            "locations": n_locations,
            "alerts_by_source": by_source,
            "alerts_by_best_precision": by_precision,
            "locations_by_precision": loc_precision,
            "alerts_by_disease": by_disease,
            "alerts_by_status": by_status,
            "alerts_by_kind": by_kind,
            "locations_by_basis": loc_basis,
        }

    def flat_rows(self, since: datetime | None = None) -> list[dict]:
        sql = "SELECT * FROM alerts_flat"
        params = {}
        if since is not None:
            sql += " WHERE published_at >= :since"
            params["since"] = since
        sql += " ORDER BY published_at DESC"
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(sql), params)]
