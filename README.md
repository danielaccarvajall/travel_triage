# Travel Triage – outbreak alert collector

Part A of Travel Triage: a program that, every 6 hours, reads official outbreak alerts (WHO, CDC, ECDC, UK FCDO), works out **which disease** and **where** (country, region or city, with coordinates), and stores them in a database used by the map and the risk rules.

Everything is free: sources need no API key, GeoNames and spaCy are open source, SQLite is a single file, and GitHub Actions is free for public repositories (2,000 min/month for private ones; this job uses about 2 minutes per run).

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
| Disease | `enrich/diseases.py` + `config/disease_aliases.toml` | Looks for the names of the 29 diseases of the reference table (a dictionary). Title first; only if the title names none, the body. |
| Place | `enrich/geo.py` | GeoNames (countries, regions, cities over 15,000 people) + spaCy named-entity recognition. Rules below. |
| Storage | `storage/repository.py` | SQLAlchemy: SQLite today, PostgreSQL tomorrow by changing only `TT_DATABASE_URL`. |
| Orchestration | `pipeline.py`, `cli.py` | Runs each source; if one fails, the others carry on and the error is recorded. |
| Scheduling | `.github/workflows/collect.yml` | Every 6 h: tests, collection, and a commit of `data/alerts.db` and `data/alerts.geojson`. |

### Sources

| Connector | Source | Access | Licence | Confidence |
|---|---|---|---|---|
| `who_don` | WHO Disease Outbreak News | JSON API (latest 50) | © WHO, cite source | high (official) |
| `cdc_notices` | CDC Travel Health Notices | HTML (the RSS feed stopped in Jan 2026) + each notice's page | US public domain | high, with **level 1-4** |
| `ecdc` | ECDC public health events (daily) + 5 topic RSS feeds | HTML + RSS + each event's page | CC BY 4.0 | high |
| `fcdo` | UK foreign travel advice (GOV.UK Content API) | JSON API | OGL v3 | high; only changes that name a disease are kept |

Adding a source (ReliefWeb, BEACON, news) means writing one `Connector` class and adding one line to `connectors/__init__.py`. Secondary or news sources use `source_type = SECONDARY` or `NEWS`, and their confidence automatically drops to "medium" or "low".

### Geolocation rules

1. **Countries**: first those the source states (WHO title, CDC country list, FCDO country). When the source states countries, other countries mentioned in the text are ignored: they are usually context ("as in the 2014 outbreak in Guinea").
2. **Regions and cities** are searched **only inside those countries**, so "Santa Catarina" (Brazil) is not confused with a Mexican town of the same name. Two methods: spaCy NER and a scan of GeoNames region names (spaCy's small model misses names such as "Haut-Uélé").
3. **Region vs city ambiguity**: when a name is both, the region wins unless the city has at least 1 million people ("Oregon" → state; "Nairobi" → city) or the text says "province/state/region".
4. **Fallback**: if nothing finer is found, the country is stored with `precision = "country"`, so the map can shade the country instead of placing a pin.
5. Region and country coordinates are the population-weighted centre of their cities (approximate; the `precision` field says so).

### Database

- `alerts`: one row per (source notice × disease). `alert_key` is a hash of source + notice id + disease, so **running twice never duplicates**. If the source edits a notice, the row is updated (`updated_at`), and diseases it no longer mentions are removed.
- `alert_locations`: one or more places per alert (e.g. 4 provinces of DR Congo).
- `source_runs`: last attempt and last success per source, with the error if any. The dashboard can show "CDC data updated 3 h ago".
- View `alerts_flat`: the flat record the design asks for (source, confidence, disease, country, region, city, lat, lon, date, URL, text).
- `event_key` (disease:country) lets the dashboard **group the same outbreak reported by several agencies** without deleting any of them: each report stays as evidence.

### Configuration (environment variables)

| Variable | Default |
|---|---|
| `TT_DATABASE_URL` | `sqlite:///data/alerts.db` (for PostgreSQL: `postgresql+psycopg://user:password@host/db` and install `.[postgres]`) |
| `TT_MIN_DELAY_S` | `3` seconds between requests to the same site |
| `TT_WHO_MAX_ITEMS` | `50` |
| `TT_ECDC_EVENT_PAGES` | `4` (25 events per page) |
| `TT_SPACY_MODEL` | `en_core_web_sm` |

## Known limitations

- English text only (all current sources are in English).
- spaCy's small model sometimes mislabels a place; the region scan partly compensates. `en_core_web_trf` is more accurate but much slower.
- Some ECDC reports are EU-wide summaries with no specific country: they are stored with `precision = "none"`.
- GeoNames assigns some DR Congo cities to old province codes, so a city's province can be wrong (e.g. Dungu appears in Mai-Ndombe). The city's coordinates are correct.
- If CDC or ECDC change their website's HTML, that connector will stop finding notices; the error shows in `status`, and the tests on saved responses help fix it quickly.
- Required attribution in the interface: "Contains data from ECDC (CC BY 4.0), GOV.UK (OGL v3), WHO, CDC and GeoNames (CC BY 4.0)".
