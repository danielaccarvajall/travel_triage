# <img src="static/img/brand/logo-horizontal.png" alt="Travel Triage: don't miss what they brought home" height="90">

**Travel-related infection prompts for clinicians: the patient's route, current outbreak reports and endemic risks in one place.**

A doctor seeing an unwell returning traveller enters the route and symptoms during the consultation. Travel Triage checks them against official outbreak reports, which are collected automatically every few hours, and against endemic areas. It then explains, disease by disease, what to consider, why, and which tests to request.

> **Decision support only.** The app prompts clinicians; it does not diagnose or decide. Only synthetic patients are used in this repository.

![Overview page](docs/images/overview.jpg)

**Contents:** [The problem](#the-problem) · [The app](#the-app) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Privacy](#privacy) · [Data sources and licences](#data-sources-and-licences) · [Limitations](#limitations) · [Reliability and roadmap to production](#reliability-and-roadmap-to-production) · [Repository layout](#repository-layout)

## The problem

- **Outbreak information is scattered.** WHO, CDC, ECDC, UKHSA and the UK FCDO each publish in their own format on their own website. Nobody has time to check five sites during a 10-minute appointment.
- **Country-level alerts are too broad.** "Dengue in Brazil" says little about a patient who spent two weeks in Rio. Where the source allows it, the city or region matters.
- **Key parts of the history are easy to miss**: stopovers and connecting flights, exact dates, older trips, vaccines, malaria tablets, and exposures such as fresh water or sick contacts.
- **Missed diagnoses have consequences.** A traveller back from Thailand and Bali is seen as a "viral illness" and advised ibuprofen. The illness is dengue, where anti-inflammatory drugs increase the risk of bleeding, and the patient returns with abdominal pain and bleeding gums. This is one of the synthetic demo patients.

## The app

A bar at the top switches between three pages and the interface language (English or Spanish). The sidebar holds the guided demo, the synthetic demo patients, advanced settings and the freshness of each data source.

### Overview (home page)

- **Key figures:** reports published in the last 30 days, diseases and countries with reports in the last 90 days, each with a 12-week trend, and how many sources are up to date.
- **A live map** of active reports, with counts by disease and by publisher.
- **The latest reports**, each linking to the original, and a shortcut to start an assessment.

![Overview map, reports by disease and by publisher](docs/images/overview-map.jpg)

### Patient assessment

**The form** has four steps: the patient, travel (every place with dates, including airport-only transits), prevention and exposures, and the risk assessment.
- A step bar shows which steps are complete and how many answers each one still needs.
- Nothing is assessed until **Assess risk** is pressed, and required fields must be filled in first, so the questions most often forgotten cannot be skipped.

![The travel step of the guided demo, with the Cairo transit](docs/images/form.jpg)

**The results** give each disease one epidemiological category, never a probability:
- *Potential exposure identified*;
- *Possible epidemiological match*;
- *No matching alert found in the queried sources*, which does not rule out infection;
- *Insufficient information*.

A separate **Must not miss · act today** label marks severe diseases where guidance asks for same-day action.

Each card shows its evidence in separate blocks:
- outbreak report or endemic area;
- dates and incubation;
- symptoms;
- exposures, vaccines and transits.

Each card also lists red flags and suggested tests. Diseases set aside are listed with the reason, so the clinician can disagree.

The rules also take **seasons** (where transmission months are known) and **altitude** into account. For example, Bogotá has no local malaria or dengue transmission.

**Next to the results**, the case summary stays in view:
- the route as a timeline;
- the "Must not miss" flags;
- follow-up questions, such as "did they leave the airport in Cairo?" or "any travel in the past 3 years?".

Below them are a **map** of the route and nearby reports, and a **note for the patient record**. The map draws city, region and country precision differently, so a rough location never looks exact. The note lists the route, the flags with their reasons, suggested tests and dated sources; it can be copied as text or downloaded as a PDF, and is built in memory, never saved.

![Results next to the case summary](docs/images/results.jpg)

### Worldwide outbreak map

- Every report in the database, without a patient.
- Filters by disease, publisher, status and period.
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
    S["Official sources<br/>WHO · CDC · ECDC · UKHSA · UK FCDO"] -->|"every 2–6 h<br/>(GitHub Actions)"| C["Part A: collector<br/>disease + place extraction"]
    C --> D[("data/alerts.db<br/>SQLite")]
    D --> R["Risk engine<br/>rules + endemic areas"]
    P["Clinician's form<br/>(kept in memory only)"] --> R
    R --> A["Part B: web app<br/>flags · questions · map"]
```

### Part A: outbreak alert collector (`src/outbreak_collector/`)

A GitHub Actions job runs about every 6 hours and collects the sources that are due; the Run workflow button refreshes everything on demand (see [docs/collector.md](docs/collector.md#schedule)).
- **Schedule** (set in `config/collection_schedule.toml`): WHO, CDC, ECDC and UKHSA every 2 hours; FCDO travel advice every 6 hours.
- **Extraction:** for each report it works out **which disease** (from a reference table of 38 diseases) and **where** (country, region or city), using GeoNames and spaCy. Each place records how it was found, for example "country stated by the source" or "region identified in the text".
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

All rules and thresholds are plain data in `config/`, so a clinician can review them without reading Python. Details: [docs/risk-engine.md](docs/risk-engine.md) and [docs/clinician-app.md](docs/clinician-app.md).

## Quick start

Use a **virtual environment**: a private folder of packages for this project, so old system packages cannot interfere.

**Windows (PowerShell)**, from the repository folder:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py      # opens http://localhost:8501
```

**macOS / Linux**

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py
```

Next time, you only need the activate line and `streamlit run`.

To try the app, press **Start guided demo** in the sidebar, or choose a demo patient, press *Load demo*, then **Assess risk**. Tests run offline with `pytest -q`. To run the collector yourself, see [docs/collector.md](docs/collector.md#usage).

**Deploy for free** on Streamlit Community Cloud:
1. Go to <https://share.streamlit.io> and choose *Create app*.
2. Select this repository, branch `main` and the file `streamlit_app.py`.

The app reads `data/alerts.db` from the repository, so it picks up each new collection on its own.

## Privacy

- **No patient database.** What the clinician types lives only in the browser session's memory and disappears when the tab is closed. It is never written to disk, the repository or logs.
- **No language model, and no external calls with patient data.** Places are looked up in a local GeoNames file.
- **Detailed maps, with an offline fallback.** Maps always use the Esri grey background with English place names; the tile server only sees the map area being viewed. Local country borders are drawn underneath, so the map still works if tiles cannot load.
- **Self-hosted fonts.** No font service sees who uses the app.
- **Minimal logging.** Streamlit usage statistics are off, and its logger records only warnings.
- **Public data only in the collector.** It handles only public information, and its job commits nothing but the alert database files.
- **Clinical use:** run the app inside the hospital network rather than on a public cloud.

## Data sources and licences

| Source | Used for | Licence |
|---|---|---|
| WHO Disease Outbreak News | outbreak reports | © WHO, cited |
| CDC Travel Health Notices | travel notices (levels 1–4) | US public domain |
| ECDC public health events | outbreak reports | CC BY 4.0 |
| UKHSA outbreaks under monitoring (GOV.UK) | weekly global outbreak surveillance | Open Government Licence v3 |
| UK FCDO foreign travel advice (GOV.UK) | context only, never counted as an outbreak | Open Government Licence v3 |
| Malaria Atlas Project | *P. falciparum* and *P. vivax* risk maps (~5 km) | CC BY 4.0 |
| GeoNames | place names, coordinates and elevation | CC BY 4.0 |
| Natural Earth | country borders, header map | public domain |
| Esri World Light Gray and Dark Gray Canvas | map background | Esri terms of use, with attribution |
| Plus Jakarta Sans, DM Sans, Barlow Condensed | interface fonts | SIL Open Font Licence 1.1 |
| Tabler Icons | interface icons | MIT |
| Illustrations in `static/img/art/` | Overview header and shortcut card | original artwork for this project |

Incubation periods, symptoms, tests and red flags come from `config/disease_reference.csv`, checked against CDC and WHO. Endemic areas (`config/endemic_areas.toml`) are a provisional, country-level simplification of CDC Yellow Book and WHO information. `config/local_areas.toml` adds about 40 hand-checked city-level exceptions.

## Limitations

- The rules are deliberately simple and have **not been clinically validated**.
- **Endemic areas are refined town by town**, in this order:
  1. hand-checked places, such as Bogotá (about 2,600 m, no malaria or dengue) versus the Pacific coast around Buenaventura (malaria);
  2. altitude, for every town of over 1,000 people;
  3. malaria risk maps at about 5 km.

  No public map of the dengue mosquitoes has been found yet, so dengue, Zika and chikungunya use steps 1 and 2 and the country list. Elsewhere the app says "endemic in parts of the country".
- Seasonality is applied only where transmission months are listed for a country.
- Places are extracted from report text automatically and can be wrong; the app always shows how each place was found.
- All sources are official and in English. News is supported by the data model, labelled *news (unverified)*, but no news source is connected yet.
- Scheduled GitHub runs can start late, so the app shows the real time of each source's last check.

## Reliability and roadmap to production

**Already in place**
- **Monitoring.** After each collection, and every ~6 hours, a health check looks at every source. If one fails or its data is over 24 hours old, a GitHub issue opens and e-mails the owner; it closes itself when the problem is gone.
- **Source changes.** A weekly live test against the real websites opens an issue if a source changes its format.
- **Quality.** Every pull request runs lint (ruff) and the offline tests. Dependabot proposes dependency and security updates weekly.
- **Privacy guards.** Tests fail the build if the app logs, caches or puts patient input in URLs.

**Next steps**
- More sources: ReliefWeb, BEACON, ProMED and national agencies, labelled by publisher.
- Sub-national endemic maps for more diseases.
- Clinical review of the rules with infectious-disease specialists and an epidemiologist.
- More interface languages; each one is a single JSON file.

**For hospital use**, the prototype would need:
- hosting inside the hospital network, with NHS sign-in;
- managed PostgreSQL with backups;
- a DPIA under UK GDPR;
- a clinical safety case;
- clinical validation of the rules;
- a named owner with an on-call rota.

See [docs/architecture.md](docs/architecture.md) for the full roadmap and [CONTRIBUTING.md](CONTRIBUTING.md) for how to contribute.

## Repository layout

| Path | What |
|---|---|
| `src/outbreak_collector/` | Part A: source connectors, enrichment, storage, scheduler, CLI |
| `.github/workflows/` | collection, health checks, live source checks, risk maps, CI |
| `streamlit_app.py` | Part B: the interface |
| `src/travel_triage/` | Part B: risk engine, follow-up questions, validation, maps, translations |
| `config/` | disease reference, rules, endemic and local areas, collection schedule, demo patients |
| `data/` | alert database (public data), gazetteer, country borders, local risk values |
| `static/`, `assets/` | fonts, logo, illustrations, icons and the stylesheet |
| `docs/` | technical reference and screenshots |
| `tests/` | offline tests for both parts |
