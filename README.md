# Travel Triage

Decision support for clinicians seeing an unwell returning traveller. Two parts:

* **Part A – outbreak alert collector** (`src/outbreak_collector/`): roughly every 6 hours reads official outbreak alerts and stores them in `data/alerts.db`.
* **Part B – clinician web app** (`streamlit_app.py`, `src/travel_triage/`): the clinician enters the patient's route and symptoms during the consultation; the app flags possible travel-related infections with the reasons, asks the questions that are often missed (stopovers!), and draws the route and nearby outbreaks on a map.

> **Decision support only.** The app prompts clinicians; it does not diagnose or decide. Only synthetic patients are used in this repository.

## Part B – clinician web app

### Run it locally

Use a **virtual environment** (a private folder of packages for this project). Installing into the system Python mixes these packages with old versions from other projects; for example an old NumPy 1.x makes Streamlit's tables fail with `pyarrow requires NumPy 2.0 or newer`.

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py      # opens http://localhost:8501
pytest -q                           # all tests, offline
```

Windows (PowerShell), from the repository folder:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py
```

With conda instead: `conda create -n travel-triage python=3.12`, `conda activate travel-triage`, then the same `pip install` and `streamlit run` lines. Next time, only the activate line and `streamlit run` are needed.

In the sidebar, choose a **demo patient** and press *Load demo*, or fill in the form. The app recalculates on every change.

### Deploy for free (Streamlit Community Cloud)

1. Go to <https://share.streamlit.io>, sign in with GitHub, *Create app*.
2. Repository `danielaccarvajall/travel_triage`, branch `main`, main file `streamlit_app.py`.
3. Deploy. Streamlit Cloud installs `requirements.txt` (only the app's packages, not spaCy) and reads `data/alerts.db` from the repository, which the collector refreshes every 6 hours, so the app picks up new alerts on its own.

### What the clinician sees

One page, top to bottom, in the order of a consultation. The clinician first fills in a form:

1. **Patient**: age, sex, pregnancy, history, symptoms, onset date.
2. **Travel**: a table with every place in order, stays and transits, dates, and "left the airport?".
3. **Prevention and exposures**: vaccines, malaria prophylaxis, exposures.

Nothing is assessed until **Assess risk** is pressed. The required fields (marked \*) are then checked by `src/travel_triage/validation.py`: age, sex, symptoms, onset date, at least one place with arrival and departure dates, "left the airport?" for each transit, pregnancy for women aged 12 to 55, and a tick confirming that stopovers, vaccines and exposures were asked about. Anything missing is listed in plain words and the assessment does not run, so the questions most often forgotten cannot be skipped. While the form is empty, the right-hand panel explains the three steps and lists what is often forgotten in a travel history.

After a complete form is submitted:

4. **At a glance**: counts of HIGH, LOW and *considered but not flagged*, and the red flags.
5. **Ask the patient**: follow-up questions that remain (for example older travel).
6. **Results**: one card per disease with its key reasons, suggested tests and a *Details* panel listing every reason, the reports used and disease-specific questions.
7. **Map**: the route, with outbreak reports around it.

Below the map are the diseases set aside, a downloadable text summary, source update times and *How it works*.

The interface is available in **English and Spanish** (sidebar). Every sentence lives in `src/travel_triage/locales/<language>.json`, so adding a language is a translation job: copy `en.json` and translate the values. Disease names, tests and red flags come from the reference table and stay in English. The look (colours, cards, larger type) is in `assets/style.css` and `.streamlit/config.toml`.

Design assets are free and bundled, so the app makes no font or image requests to third parties:

| Asset | Licence | Where |
|---|---|---|
| Public Sans typeface (USWDS) | SIL Open Font Licence 1.1 | `static/fonts/` (served via `server.enableStaticServing`) |
| Tabler Icons (line icons, no emoji) | MIT | `assets/icons/` |
| Header world map | public domain (drawn from Natural Earth by `scripts/build_banner_art.py`) | `static/img/world.svg` |

### Reading a report: publisher, level, status and place

Each outbreak report shows the following separately, so that none of them is mistaken for the patient's risk:

* **Publisher** (`source_authority`): official public-health agency (WHO, CDC, ECDC), government travel advice (UK FCDO), secondary source or news. Map colours mean this, not risk.
* **Source's own level** (`alert_level`): e.g. CDC travel notice Level 1–4, with the source's explanation of its scale. It is travel advice, not a probability of infection. HIGH/LOW in the app are prompts, not probabilities either.
* **Kind**: FCDO items are `travel_advice`. They appear under *Travel advice (context)* and never count as an outbreak at a visited place.
* **Status and dates**: active / closed / historical / not stated, the publication date, and *used as evidence until*. That date is the source's end date when it gives one; otherwise it is this app's rule (publication + 90–365 days, depending on the source).
* **Location basis**: country stated by the source, or country / region / city found automatically in the text, which can be wrong. A region is drawn as a dashed ring around its approximate centre, an area rather than the place of cases.

The collector refreshes about every 6 hours. GitHub's scheduled runs can be delayed, so the app shows the real time of each source's last successful check.

### How the risk engine works (`src/travel_triage/rules.py`)

For every disease of `config/disease_reference.csv` and every place on the route, four questions, each answer shown as a reason:

1. **Link**: an outbreak report at that place whose period overlaps the stay (from 30 days before publication to 90-365 days after, depending on the source), or the country is endemic (`config/endemic_areas.toml`). A report more than 500 km from the city the patient visited counts as a weaker "same country, far away" link. UK FCDO travel advice is shown as context but never creates a link on its own ("Ebola screening at Ghana's airport" is not an outbreak in Ghana).
2. **Timing**: exposure could have happened any day of the stay, so onset must be at least the minimum incubation after *arriving* and at most the maximum incubation + a margin (default 7 days, adjustable) after *leaving*. A missing departure date is taken from the arrival at the next place.
3. **Symptoms**: the symptoms ticked are compared with the table's `key_symptoms` text. Fever, chills, headache, muscle pain, fatigue and vomiting are *non-specific*.
4. **Modifiers**: matching exposures, effective vaccines (yellow fever, hepatitis A, MMR, polio lower HIGH to LOW), airport-only transits and partly endemic countries cap at LOW.

| Result | When (simplified) |
|---|---|
| **HIGH** | outbreak near a visited place + a specific symptom, a matching exposure or a must-not-miss disease; *or* must-not-miss disease (falciparum malaria, viral haemorrhagic fevers, meningococcal disease, MERS...) in season with a specific symptom or exposure (malaria: fever alone); *or* strong symptoms + matching exposure; *or* 2+ specific symptoms; *or* animal bite in a rabies area. Diseases spread by close contact (Ebola, Lassa, MERS...) also need a matching exposure, as in the UK viral haemorrhagic fever risk assessment. |
| **LOW** | a link and plausible timing, but weaker evidence. |
| **Not flagged** | timing impossible, no fitting symptom, or endemic-only with only non-specific symptoms. Still listed with the reason. |

All thresholds and vocabularies (symptoms, exposures, vaccines, must-not-miss list, alert windows) are in `config/risk_rules.toml`, so a clinician can review them without reading Python. Follow-up prompts (`followup.py`) are rules over the patient record: stopovers not asked, transit without "left the airport?", missing dates, gaps between places, onset missing, prophylaxis, vaccines and exposures relevant to the route, pregnancy when it changes management, and older travel (P. vivax up to 3 years).

### Privacy

* No patient database: what the clinician types lives in the browser session's memory and disappears when the tab is closed.
* No external calls with patient data and no language model. Places are found in a local GeoNames file (`data/places.csv.gz`), not a web geocoder.
* The optional map background loads OpenStreetMap tiles, which only reveal the map area viewed. Untick it for a fully offline map drawn from `data/world_countries.geojson`.
* Streamlit usage statistics are switched off and its logger only records warnings (`.streamlit/config.toml`); the app itself never logs, prints or writes what is typed. Only the outbreak database (public data) lives in the repository; patient data never goes there or into GitHub Actions logs.
* For real clinical use, run it inside the hospital network rather than on a public cloud.

### Demo patients (synthetic, `config/demo_cases.json`)

Dates are stored as "days before today" so the demos keep matching the live alert data.

| Demo | Shows |
|---|---|
| Fever and rash after Thailand and Bali | dengue missed in primary care (given ibuprofen); Zika alert in Indonesia, pregnancy question |
| Fever after visiting family in Lagos, stopover in Cairo | **incomplete on purpose**: Assess risk lists what is missing ("did they leave the airport in Cairo?", exposures). Once filled in: falciparum malaria HIGH with no prophylaxis; yellow fever lowered by vaccination |
| Healthcare worker back from North Kivu | Ebola HIGH from WHO/CDC reports + exposure, "isolate first" red flag; airport transit in Addis Ababa |
| Cough four months after Spain | everything set aside by timing, "consider causes unrelated to travel" |
| Fever weeks after swimming in Lake Malawi | **incomplete on purpose** (Zanzibar departure date, vaccine check). Once filled in: schistosomiasis (Katayama) HIGH; Ebola in Kenya excluded by timing |
| Pneumonia after Umrah | MERS HIGH from outbreak reports + camel contact |

### Files

| Path | What |
|---|---|
| `streamlit_app.py` | the interface only |
| `src/travel_triage/rules.py` | risk engine |
| `src/travel_triage/followup.py` | follow-up prompts |
| `src/travel_triage/validation.py` | required fields checked by "Assess risk" |
| `src/travel_triage/mapview.py` | Folium map |
| `src/travel_triage/places.py` | local gazetteer |
| `src/travel_triage/alerts.py` | reads the collector's database |
| `src/travel_triage/reference.py` | loads the config files |
| `config/endemic_areas.toml` | endemic countries per disease (provisional) |
| `config/risk_rules.toml` | thresholds and vocabularies |
| `scripts/build_banner_art.py` | draws the header world map |
| `scripts/build_app_geodata.py` | rebuilds `data/places.csv.gz` and `data/world_countries.geojson` |

### Known limitations (Part B)

* Endemic areas are country-level and provisional; risk inside a country varies a lot (shown as "endemic in parts of the country").
* The rules are deliberately simple and have not been clinically validated.
* Small countries missing from the 1:110m borders are drawn as a circle instead of a shaded shape.

## Part A – outbreak alert collector

A program that, roughly every 6 hours, reads official outbreak alerts (WHO, CDC, ECDC, UK FCDO), works out **which disease** and **where** (country, region or city, with coordinates), and stores them in a database used by the map and the risk rules.

Everything is free: sources need no API key, GeoNames and spaCy are open source, SQLite is a single file, and GitHub Actions is free for public repositories (2,000 min/month for private ones; this job uses about 2 minutes per run).

### Usage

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

### How it works (from source to map)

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
| Scheduling | `.github/workflows/collect.yml` | About every 6 h (see "Schedule" below): tests, collection, and a commit of `data/alerts.db` and `data/alerts.geojson` only. |

#### Sources

| Connector | Source | Access | Licence | `source_authority` | `alert_kind` | `alert_level` | Status from source |
|---|---|---|---|---|---|---|---|
| `who_don` | WHO Disease Outbreak News | JSON API (latest 50) | © WHO, cite source | `official_agency` | `outbreak_report` | – | no |
| `cdc_notices` | CDC Travel Health Notices | HTML (RSS stopped Jan 2026) + each notice's page | US public domain | `official_agency` | `travel_notice` | Level 1-4 | yes: listed = active |
| `ecdc` | ECDC public health events (daily) + 5 topic RSS feeds | HTML + RSS + each event's page | CC BY 4.0 | `official_agency` | `outbreak_report` | Outbreaks / Periodic monitoring | yes: Active / Not active |
| `fcdo` | UK foreign travel advice (GOV.UK Content API) | JSON API | OGL v3 | `government_advisory` | `travel_advice` | – | latest update = active; older = historical |

Adding a source (ReliefWeb, BEACON, news) means writing one `Connector` class and adding one line to `connectors/__init__.py`, declaring its `source_authority` (`secondary`, `news`...) and `alert_kind`.

### Who says it vs how serious it is

Two things that are easy to mix up are stored separately:

- **`source_authority`** says who publishes: a public-health agency (WHO, CDC, ECDC), a government travel advisory (FCDO), a secondary aggregator or the news. It describes the reliability of the publisher.
- **`alert_level`** is the source's *own* classification, when it has one, and **`alert_level_scale`** explains it. CDC levels 1-4 are **travel advisory levels**, not the probability that a patient is infected, and they cannot be compared with another source's categories.

**FCDO is complementary.** It publishes travel and safety advice, not epidemiological reports. Its alerts are `alert_kind = travel_advice`, and an FCDO update is kept only if it names a disease **and** uses outbreak language (outbreak, cases, screening, epidemic...). "Health risks you may face in Chad, including dengue" is generic advice and is not stored as an alert.

### Is the alert still current?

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

#### Geolocation rules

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

#### Database

- `alerts`: one row per (source notice × disease). `alert_key` is a hash of source + notice id + disease, so **running twice never duplicates**. If the source edits a notice, the row is updated (`updated_at`). ECDC weekly updates of one event share the event code, so they update one alert instead of creating a new one each week.
- `alert_locations`: one or more places per alert (e.g. 4 provinces of DR Congo), each with its precision (see below).
- `source_runs`: last attempt and last success per source, with the error if any. The dashboard can show "CDC data updated 3 h ago".
- View `alerts_flat`: one row per alert and place with every field above, ready for the app and the GeoJSON export.
- `schema_meta`: schema version. The database is derived data, so after a schema change the collector stops with a clear message: delete `data/alerts.db` and run `collect` again.
- `event_key` (disease:country) lets the dashboard **group the same outbreak reported by several agencies** without deleting any of them: each report stays as evidence.

#### Configuration (environment variables)

| Variable | Default |
|---|---|
| `TT_DATABASE_URL` | `sqlite:///data/alerts.db` (for PostgreSQL: `postgresql+psycopg://user:password@host/db` and install `.[postgres]`) |
| `TT_MIN_DELAY_S` | `3` seconds between requests to the same site |
| `TT_WHO_MAX_ITEMS` | `50` |
| `TT_ECDC_EVENT_PAGES` | `4` (25 events per page) |
| `TT_SPACY_MODEL` | `en_core_web_sm` |

### Schedule

GitHub Actions runs the job at about 00:17, 06:17, 12:17 and 18:17 UTC, but **scheduled jobs can start late or occasionally be skipped** when GitHub is busy (and the schedule of a new repository can take a while to start). The app should therefore never promise "updated every 6 hours"; it should show each source's real `last_success_at` from `source_runs` (e.g. "CDC data last updated 3 h ago").

### Privacy: no clinical data here

The collector only handles public information published by health agencies. It never receives patient or clinician input.

- The scheduled job commits **only** `data/alerts.db` and `data/alerts.geojson`, and fails without committing if any other file changed.
- Logs contain only source URLs, counts and errors.
- `.gitignore` excludes common locations for local clinical data (`data/clinical/`, `data/patients/`, `*.patient.*`, `.streamlit/secrets.toml`). Data entered by clinicians in the app must never be written to this repository, the database or the Actions logs.

### Known limitations

- English text only (all current sources are in English).
- spaCy's small model sometimes mislabels a place; the region scan partly compensates. `en_core_web_trf` is more accurate but much slower.
- Some ECDC reports are EU-wide summaries with no specific country: they are stored with `precision = "none"`.
- GeoNames assigns some DR Congo cities to old province codes, so a city's province can be wrong (e.g. Dungu appears in Mai-Ndombe). The city's coordinates are correct.
- If CDC or ECDC change their website's HTML, that connector will stop finding notices; the error shows in `status`, and the tests on saved responses help fix it quickly.
- Required attribution in the interface: "Contains data from ECDC (CC BY 4.0), GOV.UK (OGL v3), WHO, CDC and GeoNames (CC BY 4.0)" (shown in the app's *Method & sources* tab, plus Natural Earth for the borders).
