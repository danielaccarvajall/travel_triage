# Part A: outbreak alert collector (technical reference)

Back to the [README](../README.md).

A program that, every few hours, reads official outbreak alerts (WHO, CDC, ECDC, UK FCDO), works out **which disease** and **where** (country, region or city, with coordinates), and stores them in a database used by the map and the risk rules.

Everything is free: sources need no API key, GeoNames and spaCy are open source, SQLite is a single file, and GitHub Actions is free and unlimited for public repositories, which this one is.

## Usage

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m spacy download en_core_web_sm

python -m outbreak_collector collect            # all sources
python -m outbreak_collector collect --sources who_don,cdc_notices
python -m outbreak_collector collect --refresh  # re-process stored items (after editing aliases or geo rules)
python -m outbreak_collector status             # last update per source
python -m outbreak_collector stats              # alert counts and geographic precision
python -m outbreak_collector export alerts.geojson --days 90   # for the map
pytest -q                                       # tests (offline)
```

The first run takes about 10 minutes because it reads the detail page of every new notice (CDC asks for 20 s between requests, and ECDC answers 429 "too many requests" if you go faster). To keep runs short, each run reads at most 40 new detail pages per source (`--max-details`); the rest are picked up on the next run. Normal runs take about 1 minute because unchanged notices are skipped. GeoNames (~3 MB) downloads itself on the first run into `data/geonames/`.

## How it works (from source to map)

```
 source ──fetch()──► response ──parse()──► RawItem ──enrich──► Alert + Locations ──► SQL
 (network)           (JSON/HTML/RSS)       (text)    disease     (normalised)          (SQLite)
                                                     + places
```

| Step | File | What it does |
|---|---|---|
| Connectors | `src/outbreak_collector/connectors/` | One per source, all with the same interface (`fetch`, `parse`, `fetch_detail`). `parse` never touches the network, so tests run on saved real responses. |
| HTTP client | `http.py` | Reads and obeys `robots.txt`, waits between requests to the same site (3 s, or whatever the site asks for: CDC 20 s), retries on 429/5xx with growing pauses. |
| Disease | `enrich/diseases.py` + `config/disease_aliases.toml` | Looks for the names of the 38 diseases of the reference table (a dictionary). Title first; only if the title names none, the body. |
| Place | `enrich/geo.py` | GeoNames (countries, regions, cities over 15,000 people) + spaCy named-entity recognition. Rules below. |
| Storage | `storage/repository.py` | SQLAlchemy: SQLite today, PostgreSQL tomorrow by changing only `TT_DATABASE_URL`. |
| Orchestration | `pipeline.py`, `cli.py` | Runs each source; if one fails, the others carry on and the error is recorded. |
| Scheduling | `.github/workflows/collect.yml` | Hourly wake-up, each source collected when due (see "Schedule" below): tests, collection, and a commit of `data/alerts.db` and `data/alerts.geojson` only. |

### Sources

| Connector | Source | Access | Licence | `source_authority` | `alert_kind` | `alert_level` | Status from source |
|---|---|---|---|---|---|---|---|
| `who_don` | WHO Disease Outbreak News | JSON API (latest 50) | © WHO, cite source | `official_agency` | `outbreak_report` | – | no |
| `cdc_notices` | CDC Travel Health Notices | HTML (RSS stopped Jan 2026) + each notice's page | US public domain | `official_agency` | `travel_notice` | Level 1-4 | yes: listed = active |
| `ecdc` | ECDC public health events (daily) + 5 topic RSS feeds | HTML + RSS + each event's page | CC BY 4.0 | `official_agency` | `outbreak_report` | Outbreaks / Periodic monitoring | yes: Active / Not active |
| `fcdo` | UK foreign travel advice (GOV.UK Content API) | JSON API | OGL v3 | `government_advisory` | `travel_advice` | – | latest update = active; older = historical |

Adding a source (ReliefWeb, BEACON, news) means writing one `Connector` class and adding one line to `connectors/__init__.py`, declaring its `source_authority` (`secondary`, `news`...) and `alert_kind`.

## Reviewing early signals

The **Signals to verify** section on Overview reads the public, manually curated [signal register](../config/outbreak_signals.json). Use it for leads from local news or other sources that warrant a closer look. The collector, outbreak counts, maps, exports and patient assessments use their existing data sources.

1. Add a lead to the register through a pull request. Record the publisher, publication date, reported location and original public link. Use one entry per lead and a short, neutral summary as the title. Keep patient details out of entries and review notes.
2. A maintainer or designated reviewer opens the source and checks the disease or syndrome, event date, affected area and whether the source reports suspected or confirmed cases. Look for the original health agency statement or independent reporting with attributable evidence. Several articles quoting one statement count as one source.
3. Record the reviewer's public handle, review date and a brief public rationale. Use `pending` when the evidence is inconclusive, `corroborated` when a separate source supports the reported event, or `dismissed` for a duplicate, correction or unsupported claim that should be closed. Include the supporting link for corroboration and a correction link for dismissal when available. Without a review record, a new entry defaults to pending.
4. Review the change in GitHub before merging through the project's normal process. The register shows the latest decision, and Git history records previous decisions. A corroborated lead stays in this section. To use an official report for surveillance or assessment, ingest that original report through the normal collector process.

Example record with placeholder content:

```json
{
  "title": "Reported cluster under investigation",
  "publisher": "Example local outlet",
  "source_url": "https://example.org/original-report",
  "published": "2026-11-29",
  "country_code": "GB",
  "place": "Example district",
  "review": {
    "status": "corroborated",
    "reviewer": "reviewer-handle",
    "reviewed_on": "2026-11-30",
    "rationale": "A public health bulletin describes the same cluster and location.",
    "evidence_url": "https://example.com/public-bulletin"
  }
}
```

## Who says it vs how serious it is

Two things that are easy to mix up are stored separately:

- **`source_authority`** says who publishes: a public-health agency (WHO, CDC, ECDC), a government travel advisory (FCDO), a secondary aggregator or the news. It describes the reliability of the publisher.
- **`alert_level`** is the source's *own* classification, when it has one, and **`alert_level_scale`** explains it. CDC levels 1-4 are **travel advisory levels**, not the probability that a patient is infected, and they cannot be compared with another source's categories.

**FCDO is complementary.** It publishes travel and safety advice, not epidemiological reports. Its alerts are `alert_kind = travel_advice`, and an FCDO update is kept only if it names a disease **and** uses outbreak language (outbreak, cases, screening, epidemic...). "Health risks you may face in Chad, including dengue" is generic advice and is not stored as an alert.

## Is the alert still current?

Each alert records:

| Field | Meaning |
|---|---|
| `published_at` | Publication date given by the source |
| `source_updated_at` | Last modification according to the source (WHO `LastModified`, CDC "Updated" date, ECDC update date, FCDO `public_updated_at`) |
| `first_seen_at` / `last_seen_at` | First and last collector run in which the source listed it |
| `status` | `active`, `closed`, `historical` or `unknown` |
| `status_reason` | Plain-language reason for the status |
| `ends_at` | End date, only when the source states one |
| `listed_by_source` | `false` once the item no longer appears in the source's listing |

Rules: the status comes from the source when it states one (CDC lists only current notices; ECDC marks events Active / Not active). Otherwise it is `unknown`, and becomes `historical` once the report is more than 365 days old.

**Nothing is deleted when it disappears from a source.** Only CDC and FCDO publish a *complete* list of what is current, so only there does absence mean anything. Even then the row is kept and flagged: a CDC notice that disappears becomes `unknown` ("no longer listed; CDC does not state an end date"), and an older FCDO update becomes `historical` ("superseded by a newer update"). As a safety net, if a listing suddenly shows less than half of what it showed before, the collector assumes the page broke and flags nothing. WHO and ECDC are read as a window of the latest items, so an item leaving that window says nothing about the outbreak.

## Geolocation rules

1. **Countries**: first those the source states (WHO title, CDC country list, FCDO country). When the source states countries, other countries mentioned in the text are ignored: they are usually context ("as in the 2014 outbreak in Guinea").
2. **Regions and cities** are searched **only inside those countries**, so "Santa Catarina" (Brazil) is not confused with a Mexican town of the same name. Two methods: spaCy NER and a scan of GeoNames region names (spaCy's small model misses names such as "Haut-Uélé").
3. **Region vs city ambiguity**: when a name is both, the region wins unless the city has at least 1 million people ("Oregon" → state; "Nairobi" → city) or the text says "province/state/region".
4. **Fallback**: if nothing finer is found, the country is stored with `precision = "country"`, so the map can shade the country instead of placing a pin.
5. Region and country coordinates are the population-weighted centre of their cities. They are **not** the location of the outbreak and are flagged `coords_approximate = true`.

Automatic place extraction can be wrong, so every location says how it was found. The app should show this to the user:

| `precision` | `location_basis` | Show as |
|---|---|---|
| `country` | `stated_by_source` | Country confirmed by the source |
| `country` | `found_in_text` | Country identified in the text |
| `admin1` | `found_in_text` | Region identified in the text (approximate area) |
| `city` | `found_in_text` | City identified in the text |
| `none` | `none` | Location not identified |

`method` gives the detail (`source_field`, `title`, `ner`, `gazetteer`).

## Database

- `alerts`: one row per (source notice × disease). `alert_key` is a hash of source + notice id + disease, so **running twice never duplicates**. If the source edits a notice, the row is updated (`updated_at`). ECDC weekly updates of one event share the event code, so they update one alert instead of creating a new one each week.
- `alert_locations`: one or more places per alert (e.g. 4 provinces of DR Congo), each with its precision (see "Geolocation rules" above).
- `source_runs`: last attempt and last success per source, with the error if any. The dashboard can show "CDC data updated 3 h ago".
- View `alerts_flat`: one row per alert and place with every field above, ready for the app and the GeoJSON export.
- `schema_meta`: schema version. The database is derived data, so after a schema change the collector stops with a clear message: delete `data/alerts.db` and run `collect` again.
- `event_key` (disease:country) lets the dashboard **group the same outbreak reported by several agencies** without deleting any of them: each report stays as evidence.

## Configuration (environment variables)

| Variable | Default |
|---|---|
| `TT_DATABASE_URL` | `sqlite:///data/alerts.db` (for PostgreSQL: `postgresql+psycopg://user:password@host/db` and install `.[postgres]`) |
| `TT_MIN_DELAY_S` | `3` seconds between requests to the same site |
| `TT_WHO_MAX_ITEMS` | `50` |
| `TT_ECDC_EVENT_PAGES` | `4` (25 events per page) |
| `TT_SPACY_MODEL` | `en_core_web_sm` |

## Schedule

Every automatic run collects only the sources that are **due**, i.e. whose interval in `config/collection_schedule.toml` has passed since their last attempt (`python -m outbreak_collector collect --due`); a manual "Run workflow" collects every source. A source counts as due up to 15 minutes early, so that a run which starts a few minutes earlier than the previous one does not wait a whole extra hour.

**What starts the runs.** GitHub runs `schedule` triggers on a best-effort basis and can delay or drop them without warning. For this repository it dropped most of them: on 25-26 Nov 2026 the hourly cron started only 2 of about 18 runs, and between 27 Nov and 1 Dec the 6-hourly cron started about 2 runs a day instead of 4, up to 4.5 hours late. So `.github/workflows/collect.yml` does not rely on the cron:

1. Each run ends with a `timer` job that waits about an hour (`sleep 3300`) and then starts the next run itself through the `workflow_dispatch` API, using the built-in `GITHUB_TOKEN` (GitHub allows this token to start `workflow_dispatch` runs, so no personal token or secret is needed). Runs started this way are not subject to the scheduler's delays.
2. The hourly cron (`17 * * * *`) stays only as a backup that restarts this chain if it ever stops, for example after a GitHub outage.
3. The timer has its own concurrency group with `cancel-in-progress`, so a newer timer cancels the older one and there is always exactly one chain. A cancelled timer in the Actions tab is expected, not an error.

Waiting uses runner time (about 55 minutes per hour), which is free and unlimited because the repository is public. If the repository became private again, this would exceed the 2,000 free minutes a month; the alternative then is a free external scheduler (for example cron-job.org) calling the `workflow_dispatch` API with a fine-grained token that has only "Actions: read and write" on this repository, and removing the `timer` job.

To refresh the data on demand, for example before a demo, use **Actions → Collect outbreak alerts → Run workflow**, which collects every source.

**Safety net.** The `collect` job has a concurrency group, so two collections never run at the same time.

Even so, the app should never promise "updated every N hours"; it shows each source's real `last_success_at` from `source_runs` (e.g. "CDC data last updated 3 h ago"), and the separate health workflow opens an issue if any source is older than 24 hours.

## Privacy: no clinical data here

The collector only handles public information published by health agencies. It never receives patient or clinician input.

- The scheduled job commits **only** `data/alerts.db` and `data/alerts.geojson`, and fails without committing if any other file changed.
- Logs contain only source URLs, counts and errors.
- `.gitignore` excludes common locations for local clinical data (`data/clinical/`, `data/patients/`, `*.patient.*`, `.streamlit/secrets.toml`). Data entered by clinicians in the app must never be written to this repository, the database or the Actions logs.

## Known limitations

- English text only (all current sources are in English).
- spaCy's small model sometimes mislabels a place; the region scan partly compensates. `en_core_web_trf` is more accurate but much slower.
- Some ECDC reports are EU-wide summaries with no specific country: they are stored with `precision = "none"`.
- GeoNames assigns some DR Congo cities to old province codes, so a city's province can be wrong (e.g. Dungu appears in Mai-Ndombe). The city's coordinates are correct.
- If CDC or ECDC change their website's HTML, that connector will stop finding notices; the error shows in `status`, and the tests on saved responses help fix it quickly.
- Required attribution in the interface: "Contains data from ECDC (CC BY 4.0), GOV.UK (OGL v3), WHO, CDC and GeoNames (CC BY 4.0)" (shown at the end of the app's *How it works, sources and privacy* section, plus Natural Earth for the borders).
