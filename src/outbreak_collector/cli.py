"""Single command-line entry point.

python -m outbreak_collector collect            # all sources
python -m outbreak_collector collect --sources who_don,cdc_notices
python -m outbreak_collector collect --refresh  # re-process stored items
python -m outbreak_collector stats              # counts and geo precision
python -m outbreak_collector status             # last update per source
python -m outbreak_collector health             # exit 1 if stale (>24 h) or a source fails
python -m outbreak_collector export alerts.geojson --days 90
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime, timedelta

from .config import load_settings


def _build_runtime(settings, sources: list[str] | None):
    # Imported here so `--help` stays fast (spaCy takes a few seconds to load).
    from .connectors import build_connectors
    from .enrich.diseases import DiseaseMatcher
    from .enrich.geo import Gazetteer, GeoResolver
    from .http import PoliteHttpClient
    from .pipeline import Enricher

    available = build_connectors(settings)
    if sources:
        unknown = set(sources) - set(available)
        if unknown:
            raise SystemExit(
                f"Unknown source(s): {', '.join(sorted(unknown))}. Available: {', '.join(available)}"
            )
        connectors = [available[s] for s in sources]
    else:
        connectors = list(available.values())

    diseases = DiseaseMatcher.from_files(settings.disease_table, settings.disease_aliases)
    gazetteer = Gazetteer.load(settings.geonames_dir)
    geo = GeoResolver.with_spacy(gazetteer, settings.spacy_model, is_disease_name=diseases.mentions)
    http = PoliteHttpClient(
        settings.user_agent, settings.http_timeout_s, settings.min_delay_s, host_delays=settings.host_delays
    )
    return connectors, http, Enricher(diseases, geo)


def cmd_collect(args, settings) -> int:
    from .pipeline import run_collection
    from .storage import AlertRepository

    repo = AlertRepository(settings.database_url)
    repo.init_schema()
    sources = [s.strip() for s in args.sources.split(",")] if args.sources else None
    if args.due:
        from .connectors import build_connectors
        from .scheduler import due_sources

        if sources or args.refresh:
            raise SystemExit(
                "--due cannot be combined with --sources or --refresh"
            )

        sources = due_sources(
            repo, build_connectors(settings)
        )

        if not sources:
            print("No sources are due for collection.")
            return 0

        print("Sources due:", ", ".join(sources))

    connectors, http, enricher = _build_runtime(settings, sources)
    reports = run_collection(
        connectors, http, enricher, repo, refresh=args.refresh, max_details=args.max_details
    )

    print(
        f"{'source':<14}{'status':<8}{'items':>6}{'unchanged':>10}{'details':>9}{'deferred':>9}"
        f"{'alerts':>8}{'new':>6}{'updated':>9}"
    )
    for r in reports:
        print(
            f"{r.source:<14}{'ok' if r.ok else 'ERROR':<8}{r.items:>6}{r.skipped_unchanged:>10}"
            f"{r.details_fetched:>9}{r.deferred:>9}{r.alerts:>8}{r.result.new:>6}{r.result.updated:>9}"
            + (f"  {r.error}" if r.error else "")
        )
    # Exit code 1 only if *every* source failed, so a single outage does not
    # mark the scheduled job as broken.
    return 0 if any(r.ok for r in reports) else 1


def cmd_stats(args, settings) -> int:
    from .storage import AlertRepository

    repo = AlertRepository(settings.database_url)
    repo.init_schema()
    print(json.dumps(repo.stats(), indent=2, default=str))
    return 0


def cmd_health(args, settings) -> int:
    """Exit 0 if every source updated within --max-age-hours and its last run
    succeeded; exit 1 otherwise. Used by the workflows to raise an alert."""
    from .connectors import build_connectors
    from .health import check_health
    from .storage import AlertRepository

    repo = AlertRepository(settings.database_url)
    repo.init_schema()
    report = check_health(
        repo, max_age_hours=args.max_age_hours, expected_sources=list(build_connectors(settings))
    )
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as fh:
            fh.write(report.summary_markdown() + "\n")
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, default=str))
    else:
        print(report.summary_markdown())
        print(
            "\nHEALTHY"
            if report.healthy
            else f"\nPROBLEM: stale={report.stale} failing={', '.join(report.failing) or '-'}"
        )
    return 0 if report.healthy else 1


def cmd_status(args, settings) -> int:
    from .storage import AlertRepository

    repo = AlertRepository(settings.database_url)
    repo.init_schema()
    for row in repo.source_status():
        print(
            f"{row['source']:<14}{row['status']:<7}last success: {row['last_success_at']}  "
            f"items: {row['items_fetched']}  error: {row['error'] or '-'}"
        )
    return 0


def cmd_export(args, settings) -> int:
    """Write a GeoJSON file the map can load directly (one point per place)."""
    from .storage import AlertRepository

    repo = AlertRepository(settings.database_url)
    since = datetime.now(UTC) - timedelta(days=args.days) if args.days else None
    features = []
    for row in repo.flat_rows(since):
        if row["lat"] is None:
            continue
        props = {
            k: (str(v) if isinstance(v, datetime) else v)
            for k, v in row.items()
            if k not in {"lat", "lon", "raw_text"}
        }
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
                "properties": props,
            }
        )
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": features}, fh, ensure_ascii=False, indent=1)
    print(f"Wrote {len(features)} features to {args.output}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="outbreak-collector", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("collect", help="fetch all (or some) sources and update the database")
    p.add_argument("--sources", help="comma-separated connector names (default: all)")
    p.add_argument(
        "--refresh",
        action="store_true",
        help="re-process items even if unchanged (after editing aliases or geo rules)",
    )
    p.add_argument(
        "--max-details",
        type=int,
        default=40,
        help="max new items with detail pages per source and run; the rest wait "
        "for the next run (default 40)",
    )
    p.add_argument(
        "--due",
        action="store_true",
        help="collect only sources due for an update",
    )
    p.set_defaults(func=cmd_collect)

    sub.add_parser("stats", help="alert counts and geographic precision").set_defaults(func=cmd_stats)
    sub.add_parser("status", help="last update time per source").set_defaults(func=cmd_status)

    p = sub.add_parser("health", help="exit 1 if data is stale or a source is failing")
    p.add_argument("--max-age-hours", type=float, default=24)
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--markdown", help="also write a Markdown summary to this file")
    p.set_defaults(func=cmd_health)

    p = sub.add_parser("export", help="export alerts as GeoJSON for the map")
    p.add_argument("output")
    p.add_argument("--days", type=int, default=None, help="only alerts published in the last N days")
    p.set_defaults(func=cmd_export)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return args.func(args, load_settings())


if __name__ == "__main__":
    sys.exit(main())
