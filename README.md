# <img src="static/img/brand/logo-horizontal.png" alt="Travel Triage: don't miss what they brought home" height="90">

## Every trip, checked against today's outbreaks.

**Travel-related infection prompts for clinicians: the patient's route, current outbreak reports, endemic risks and the GP record in one place.**

A clinician in Accident and Emergency (A&E) or general practice sees an unwell returning traveller. They enter the route and symptoms during the consultation. Travel Triage checks them against official outbreak reports, collected automatically several times a day, against endemic areas, and against the patient's GP record (medications, blood results, past travel). It returns a **Travel Triage Card**: what to act on today, what to keep in the differential diagnosis, and why, with every flag traced back to its evidence.

> **Clinical decision support only.** The app prompts clinicians; it does not diagnose or decide. Only synthetic patients are used in this repository.

![Overview page](docs/images/overview.jpg)

**Contents:** [The problem](#the-problem) · [The app](#the-app) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Privacy](#privacy) · [Data sources and attribution](#data-sources-and-attribution) · [Limitations](#limitations) · [Reliability and roadmap to production](#reliability-and-roadmap-to-production) · [Repository layout](#repository-layout) · [Copyright](#copyright)

## The problem

- **Outbreak information is scattered.** The World Health Organization (WHO), the US Centers for Disease Control and Prevention (CDC), the European Centre for Disease Prevention and Control (ECDC), the Pan American Health Organization (PAHO), the UK Health Security Agency (UKHSA), the UK National Travel Health Network and Centre (NaTHNaC) and the UK Foreign, Commonwealth and Development Office (FCDO) each publish in their own format on their own website. Nobody has time to check seven sites during a 10-minute appointment.
- **Country-level alerts are too broad.** "Dengue in Brazil" says little about a patient who spent two weeks in Rio. Where the source allows it, the city or region matters.
- **Key parts of the history are easy to miss**: stopovers and connecting flights, exact dates, older trips, vaccines, malaria tablets, and exposures such as fresh water or sick contacts.
- **The answer is sometimes already in the GP record.** A course of steroids, a raised eosinophil count or years lived abroad can change what must be tested today, but the record and the travel history are rarely read together.
- **Missed diagnoses have consequences.** A traveller back from Thailand is seen as a "viral illness" and advised ibuprofen. The illness is dengue, where non-steroidal anti-inflammatory drugs (NSAIDs) increase the risk of bleeding. A patient who once lived in Bangladesh starts prednisolone, and a dormant *Strongyloides* infection becomes life-threatening. Both are synthetic demo patients.

## The app

A bar at the top switches between three pages (Overview, Patient assessment, Worldwide outbreak map) and the interface language (English or Spanish). The sidebar holds the guided demo, the synthetic demo patients, advanced settings and the freshness of each data source.

### Overview (home page)

- **Key figures:** reports published in the last 30 days, diseases and countries with reports in the last 90 days, each with a 12-week trend, and how many sources are up to date.
- **A live map** of active reports, with counts by disease and by publisher.
- **The latest reports**, each linking to the original, and a shortcut to start an assessment.

![Overview map, reports by disease and by publisher](docs/images/overview-map.jpg)

### Patient assessment

**1. The intake form** has four steps: the patient (age, sex, pregnancy, history, symptoms, onset date), travel (every place with dates, including airport-only transits), prevention and exposures, and the risk assessment.
- A step bar shows which steps are complete and how many answers each one still needs.
- Nothing is assessed until **Assess risk** is pressed, and required fields must be filled in first, so the questions most often forgotten (stopovers, vaccines, exposures) cannot be skipped.

![The travel step of the guided demo, with the Cairo transit](docs/images/form.jpg)

**2. After Assess risk, the page splits into two panes.**

- **Left (about 40%): the case and the GP record.** A read-only summary of every answer, with an *Edit patient details* button, and under it the patient's **GP record**: a synthetic Summary Care Record in HL7 FHIR R4 format (Health Level Seven, Fast Healthcare Interoperability Resources, release 4), read automatically. It lists medications, blood results with reference ranges, conditions, travel or residence abroad and immunisations. Rows used by a flag are marked, so the clinician can see which part of the record mattered.
- **Right (about 60%): the Travel Triage Card**, in reading order:
  1. tier counts;
  2. the **Tier 1 · act today** box;
  3. a **travel and incubation timeline** (log scale from 1 day to 50 years, so a 5-day dengue and a 4-year *Strongyloides* exposure fit on one chart, with a line at the 21-day travel screen);
  4. **Ask the patient**: follow-up questions that remain, such as "did they leave the airport in Cairo?" or "any travel in the past 3 years?";
  5. every result card, grouped by tier;
  6. the diseases set aside, each with the reason, so the clinician can disagree.

![The Travel Triage Card next to the case summary](docs/images/results.jpg)

**Tiers.** Each result is placed in one of three tiers, so the most urgent actions are read first:

| Tier | What goes in it |
|---|---|
| **Tier 1 · Immediate action, isolation or urgent test** | a must-not-miss disease with a potential exposure, or a record or medication check that needs action today |
| **Tier 2 · Consider in the differential** | travel, timing and symptoms fit, including infections that appear months or years after travel |
| **Tier 3 · Routine / low likelihood** | only a possible match, for example a partly endemic country or non-specific symptoms |

Nothing is hidden or collapsed: all tiers are shown open. Each card also keeps its **epidemiological category**, never a probability:
- *Potential exposure identified*;
- *Possible epidemiological match*;
- *No matching alert found in the queried sources*, which does not rule out infection;
- *Insufficient information*.

Each card shows its evidence in separate blocks (outbreak report or endemic area; dates and incubation; symptoms; exposures, vaccines and transits), plus red flags, suggested tests, and the reports and questions behind it. Scientific names are written in italics. The rules also take **seasons** (where transmission months are known) and **altitude** into account: for example, Bogotá has no local malaria or dengue transmission.

**Record and medication checks.** Six rules read the GP record together with the route, for example:
- a systemic corticosteroid or other immunosuppressant + any past stay in a *Strongyloides* area (no time limit) = hyperinfection risk, Tier 1;
- suspected dengue + an NSAID or aspirin = advise against them;
- eosinophilia, low platelets or pancytopenia after travel to a relevant area;
- travel to a malaria area without antimalarial prophylaxis.

The medication classes, laboratory thresholds and rules are plain data in `config/host_rules.toml`.

**Audit trail.** Every alert lists exactly why it fired, one line per piece of evidence:
- **RECORD**: the field of the GP record, with its FHIR resource identifier (for example a MedicationStatement or a blood result coded in LOINC, Logical Observation Identifiers Names and Codes);
- **TRAVEL**: the place and the time between leaving it and the first symptoms;
- **RULE**: the rule applied, with its source.

![The GP record next to a Tier 1 alert and its audit trail](docs/images/record-audit.jpg)

**3. Map and clinical note.** Below the card, at full width:
- a **map** of the route and nearby reports. City, region and country precision are drawn differently, so a rough location never looks exact;
- **multilingual assessment** with nine interface languages, offline travel-name lookups and Unicode clinical notes. See [multilingual support and clinical review](docs/multilingual.md).
- a **note for the patient record** listing the route, each result with its tier and reasons, suggested tests and dated sources. It can be copied as text or downloaded as a PDF, and is built in memory, never saved.

### Demo patients (all synthetic)

The sidebar offers two groups:
- **Reference scenarios (5)**, each with a synthetic GP record in `data/fhir/`: fever after visiting family in Lagos (malaria and a Lassa fever screen); fever, rash and joint pain after Thailand (dengue, avoid NSAIDs); weight loss and a large spleen 9 months after hiking in Spain and Greece (visceral leishmaniasis); abdominal pain and sepsis after starting steroids, 4 years after living in rural Bangladesh (*Strongyloides*); and a **negative control**, cold symptoms after a weekend in Paris, which should stay quiet. `tests/test_brief_scenarios.py` checks the expected result of each one on every change.
- **More cases (6)**: missed dengue after Thailand and Bali, the Lagos route with a Cairo stopover (incomplete on purpose, to show the required questions), a healthcare worker back from North Kivu, a cough four months after Spain, fever after swimming in Lake Malawi, and pneumonia after Umrah.

Dates are stored as "days before today", so the demos keep matching the live alert data.

### Worldwide outbreak map

- Browse public reports with a mapped location and a recognised disease independently of patient assessment.
- Filter by disease, country, reported region, reporting organisation, publisher type, status and publication dates. Search disease aliases and original report titles.
- See the publication date, publisher update, collector observation and reported end where available. Download filtered report metadata as CSV, with one row per matching location.
- Counts describe surveillance reports and their locations. Multiple reports can describe the same outbreak.
- Optional malaria risk layers at about 5 km detail (Malaria Atlas Project).

![Worldwide outbreak map with the P. falciparum layer](docs/images/world.jpg)

### Sources you can trust, and their limits

Each report shows:
- who published it: an official agency, government travel advice or news;
- the source's own alert level;
- whether it is still active;
- how its place was found.

The sidebar shows when each source was last checked, with a colour:

| Colour | Meaning |
|---|---|
| Green | checked in the last 12 hours |
| Amber | 12–24 hours: a scheduled run was missed |
| Red | over 24 hours, or the last run failed |

If any source is out of date, a warning banner appears.

### Guided demo

**Start guided demo** walks down the page in seven steps, as a clinician would:
1. the patient;
2. the route, with its Cairo stopover;
3. prevention and exposures;
4. Assess risk;
5. a potential exposure to falciparum malaria, marked *act today*;
6. the route on the map;
7. the note for the record.

## How it works

```mermaid
flowchart LR
    S["Official sources<br/>WHO · CDC · ECDC · PAHO<br/>UKHSA · NaTHNaC · UK FCDO"] -->|"about every 6 h<br/>(GitHub Actions)"| C["Part A: collector<br/>disease + place extraction"]
    C --> D[("data/alerts.db<br/>SQLite")]
    D --> R["Risk engine<br/>rules + endemic areas<br/>+ record checks"]
    P["Clinician's form<br/>(kept in memory only)"] --> R
    G["GP record<br/>(synthetic FHIR R4)"] --> R
    R --> A["Part B: web app<br/>Travel Triage Card · map · note"]
```

### Part A: outbreak alert collector (`src/outbreak_collector/`)

A GitHub Actions job wakes up about every hour and collects only the sources that are due. Each run starts the next one itself, because GitHub often delays or skips scheduled runs; the **Run workflow** button refreshes every source on demand, for example just before a demo (see [docs/collector.md](docs/collector.md#schedule)).
- **Sources:** seven connectors, one file each in `src/outbreak_collector/connectors/`. PAHO publishes its alerts as PDF documents; their text is extracted and cached on disk, so the same document is not processed again on every run.
- **Schedule** (set in `config/collection_schedule.toml`): each source has its own interval, and a run collects only the sources that are due.
- **Extraction:** for each report it works out **which disease** (from a reference table of 39 diseases, `config/disease_reference.csv`) and **where** (country, region or city), using GeoNames and spaCy (an open-source natural language processing library). Each place records how it was found, for example "country stated by the source" or "region identified in the text".
- **Storage:** reports are never deleted. They are marked active, closed, historical or unknown, and running the job twice never creates duplicates.
- **Failures:** each source is fetched separately, so one failing website does not stop the others; its failure is recorded as that source's state.
- **Commits:** the job commits only the alert database files. If another run pushed in the meantime, it pulls and retries, so a collection is not lost.

Details: [docs/collector.md](docs/collector.md).

### Part B: clinician web app (`streamlit_app.py`, `src/travel_triage/`)

For every disease and every place on the route, the risk engine asks four questions and shows each answer as a reason:

1. **Link:** is there an outbreak report or an endemic area here?
2. **Timing:** did the symptoms start within the incubation period?
3. **Symptoms:** do the symptoms fit this disease?
4. **Modifiers:** do exposures, vaccines, season, altitude or airport-only transits change the picture?

The record checks then read the GP record (`src/travel_triage/fhir.py`, `host_rules.py`), and each result is given its tier. All rules and thresholds are plain data in `config/`, so a clinician can review them without reading Python. The app uses **no language model**: every result comes from written rules that can be read and tested. Details: [docs/risk-engine.md](docs/risk-engine.md) and [docs/clinician-app.md](docs/clinician-app.md).

## Quick start

Use a **virtual environment**: a private folder of packages for this project, so old system packages cannot interfere. Python 3.11 or newer is needed.

**Windows (PowerShell)**, from the repository folder:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py      # opens http://localhost:8501
```

Next time, open PowerShell in the repository folder and run only:

```powershell
.venv\Scripts\Activate.ps1
streamlit run streamlit_app.py
```

**macOS / Linux**

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py
```

**Try it:** press **Start guided demo** in the sidebar, or choose a demo patient, press *Load demo*, then **Assess risk**.

**Tests** run offline, with the virtual environment active: `pytest -q`. To run the collector yourself, see [docs/collector.md](docs/collector.md#usage).

**Deploy for free** on Streamlit Community Cloud:
1. Go to <https://share.streamlit.io> and choose *Create app*.
2. Select this repository, branch `main` and the file `streamlit_app.py`.

The app reads `data/alerts.db` from the repository, so it picks up each new collection on its own.

## Privacy

- **No patient database.** What the clinician types lives only in the browser session's memory and disappears when the tab is closed. It is never written to disk, the repository or logs.
- **No language model, and no external calls with patient data.** Places are looked up in a local GeoNames file. GP records are read from local files.
- **Synthetic records only.** Every patient and GP record in this repository is invented for demonstration.
- **Detailed maps, with an offline fallback.** Maps always use the Esri grey background with English place names; the tile server only sees the map area being viewed. If the tiles cannot load, local country borders are drawn instead.
- **Self-hosted fonts.** No font service sees who uses the app.
- **Minimal logging.** Streamlit usage statistics are off, and its logger records only warnings.
- **Public data only in the collector.** It handles only public information, and its job commits nothing but the alert database files.
- **Clinical use:** run the app inside the hospital network rather than on a public cloud.

## Data sources and attribution

Third-party data, maps, fonts and icons are **not** covered by this project's copyright notice. Each stays under its own licence, listed below, and is credited wherever it is shown in the app (alert cards, map corners and the page footer).

| Source | Used for | Licence |
|---|---|---|
| WHO Disease Outbreak News | outbreak reports | © WHO, cited |
| CDC Travel Health Notices | travel notices (levels 1–4) | US public domain |
| ECDC public health events | outbreak reports | CC BY 4.0 |
| PAHO Epidemiological Alerts and Updates | outbreak reports for the Americas (text read from the official PDF) | © PAHO, cited |
| UKHSA outbreaks under monitoring (GOV.UK) | weekly global outbreak surveillance | Open Government Licence v3 |
| NaTHNaC TravelHealthPro outbreak surveillance | outbreak reports for UK travel health professionals | © NaTHNaC, cited |
| UK FCDO foreign travel advice (GOV.UK) | context only, never counted as an outbreak | Open Government Licence v3 |
| Malaria Atlas Project | *P. falciparum* and *P. vivax* risk maps (~5 km) | CC BY 4.0, attribution required |
| GeoNames ([geonames.org](https://www.geonames.org)) | place names, coordinates and elevation | CC BY 4.0, attribution required |
| Natural Earth | country borders, header map | public domain |
| Esri World Light Gray and Dark Gray Canvas | map background | Esri terms of use; © Esri, HERE, Garmin, © OpenStreetMap contributors and the GIS User Community |
| Plus Jakarta Sans, DM Sans, Barlow Condensed | interface fonts | SIL Open Font Licence 1.1 |
| Noto Sans (Latin, Arabic, Devanagari, Simplified Chinese) | PDF clinical note | SIL Open Font Licence 1.1 |
| Tabler Icons | interface icons | MIT |
| Logo and illustrations in `static/img/` | header, navigation bar and shortcut card | original artwork for this project |

Incubation periods, symptoms, tests and red flags come from `config/disease_reference.csv`, checked against CDC and WHO. Endemic areas (`config/endemic_areas.toml`) are a provisional, country-level simplification of CDC Yellow Book and WHO information. `config/local_areas.toml` adds about 40 hand-checked city-level exceptions. The record checks in `config/host_rules.toml` link their source (WHO or UK government guidance) on each alert.

WHO and PAHO content is © the World Health Organization and the Pan American Health Organization. Every alert in the app names its publisher and links to the original report, and no agency logos are used. CDC content is a US government work. UK government content (UKHSA, FCDO) is © Crown copyright under the Open Government Licence v3.0. NaTHNaC content is © NaTHNaC, linked and cited.

## Limitations

- **Built by a team of biologists.** The team has no epidemiologist, clinician or software engineer. The rules were written from public guidance and have **not been clinically validated**; the code has not had an independent security or software review. Both are listed as requirements in the roadmap below.
- **The GP record is simulated.** The app reads synthetic FHIR R4 files from `data/fhir/`; it is not connected to any real record system.
- **Structured intake only.** The clinician fills in a form. Free-text and voice intake are not built yet.
- **Endemic areas are refined town by town**, in this order:
  1. hand-checked places, such as Bogotá (about 2,600 m, no malaria or dengue) versus the Pacific coast around Buenaventura (malaria);
  2. altitude, for every town of over 1,000 people;
  3. malaria risk maps at about 5 km.

  No public map of the dengue mosquitoes has been found yet, so dengue, Zika and chikungunya use steps 1 and 2 and the country list. Elsewhere the app says "endemic in parts of the country".
- Seasonality is applied only where transmission months are listed for a country.
- Places are extracted from report text automatically and can be wrong; the app always shows how each place was found.
- All sources are official and in English. News is supported by the data model, labelled *news (unverified)*, but no news source is connected yet.
- Scheduled GitHub runs can start late or be skipped, so the app shows the real time of each source's last check.

## Reliability and roadmap to production

**Already in place**
- **Monitoring.** After each collection, and every ~3 hours, a health check looks at every source. If one fails or its data is over 24 hours old, a GitHub issue opens and e-mails the owner; it closes itself when the problem is gone.
- **Source changes.** A weekly live test against the real websites opens an issue if a source changes its format.
- **Risk maps.** A monthly workflow rebuilds the local risk layers.
- **Quality.** Every pull request runs lint (ruff) and the offline tests, including the expected result of each reference scenario. Dependabot proposes dependency and security updates weekly.
- **Privacy guards.** Tests fail the build if the app logs, caches or puts patient input in URLs.

**Next steps for the prototype**
- Free-text intake that turns a typed history into the form, with rules rather than a language model, so no patient text leaves the machine.
- More sources: ReliefWeb, BEACON, ProMED and national agencies, labelled by publisher.
- Sub-national endemic maps for more diseases.
- More interface languages; each one is a single JSON file.

**People the project needs.** The roles missing from the current team, and what each would own:
- an **epidemiologist** to validate the endemic areas, incubation periods, seasons and the tier rules, and to define how alerts are weighted;
- an **infectious-disease clinician** and a **clinical safety officer** to review every rule and write the clinical safety case;
- a **software engineer** to own the architecture, security, hosting, testing and integration with hospital systems.

**For hospital use**, the prototype would also need:
- integration with real records through NHS interfaces (for example GP Connect or the Summary Care Record, both FHIR-based), replacing the synthetic files;
- hosting inside the hospital network, with NHS sign-in;
- managed PostgreSQL with backups;
- a Data Protection Impact Assessment (DPIA) under UK GDPR (General Data Protection Regulation);
- compliance with the NHS clinical risk standards DCB0129 and DCB0160;
- clinical validation of the rules on real, anonymised cases;
- a named owner with an on-call rota.

See [docs/architecture.md](docs/architecture.md) for the full roadmap and [CONTRIBUTING.md](CONTRIBUTING.md) for how to contribute.

## Repository layout

| Path | What |
|---|---|
| `src/outbreak_collector/` | Part A: source connectors, PDF text cache, enrichment, storage, scheduler, health check, CLI |
| `.github/workflows/` | collection, health checks, live source checks, monthly risk maps, CI |
| `streamlit_app.py` | Part B: the interface |
| `src/travel_triage/` | Part B: risk engine, record checks, FHIR reader, tiers, timeline, follow-up questions, validation, maps, note, translations |
| `config/` | disease reference, rules, record checks, endemic and local areas, collection schedule, demo patients and reference scenarios |
| `data/` | alert database (public data), synthetic GP records (`fhir/`), gazetteer, country borders, local risk values |
| `scripts/` | rebuild the gazetteer, risk layers, header art and synthetic GP records |
| `static/`, `assets/` | fonts, logo, illustrations, icons and the stylesheet |
| `docs/` | technical reference and screenshots |
| `tests/` | offline tests for both parts |

## Copyright

Copyright © 2026 The Travel Triage team. All rights reserved. This repository is public for evaluation and demonstration only; see [LICENSE](LICENSE). Third-party data keeps its own licence (see [Data sources and attribution](#data-sources-and-attribution)).
