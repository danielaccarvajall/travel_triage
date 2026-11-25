# Travel Triage

**Travel-related infection prompts for clinicians: the patient's route, current outbreak reports and endemic risks in one place.**

Travel Triage helps a doctor seeing an unwell returning traveller to ask the right questions and not miss a dangerous infection. The clinician enters the route and symptoms during the consultation. The app checks them against official outbreak reports, which are collected automatically about every 6 hours. It then explains, disease by disease, what to consider, why, and which tests to request.

> **Decision support only.** The app prompts clinicians; it does not diagnose or decide. Only synthetic patients are used in this repository.

![The Overview page: header, data freshness in the sidebar and the latest figures](docs/images/overview.jpg)

## The problem

- **Outbreak information is scattered.** WHO, CDC, ECDC and the UK FCDO each publish in their own format and on their own website. Nobody has time to check four sites during a 10-minute appointment.
- **Country-level alerts are too broad.** "Dengue in Brazil" says little about a patient who spent two weeks in Rio. Where the source allows it, the city or region matters.
- **Key parts of the history are easy to miss.** These include stopovers and connecting flights, exact dates, older trips, vaccines, malaria tablets and exposures such as fresh water or sick contacts. A transit through an affected airport, or a malaria course stopped early, changes the risk.
- **Missed diagnoses have consequences.** A typical example: a traveller back from Thailand and Bali is seen as a "viral illness" and advised ibuprofen. The illness is dengue, where anti-inflammatory drugs increase the risk of bleeding, and the patient returns days later with abdominal pain and bleeding gums. This is one of the synthetic demo patients.

## Our solution

- **A guided consultation form.** It covers the patient, every place visited with dates (including transits), vaccines, malaria prophylaxis and exposures. Nothing is assessed until **Assess risk** is pressed, and required fields block the assessment until they are filled in. This way, the questions most often forgotten cannot be skipped.
- **Epidemiological results, not probabilities.** Each disease gets one category: *Potential exposure identified*, *Possible epidemiological match*, *No matching alert found in the queried sources* (which does not rule out infection) or *Insufficient information*. A separate **Must not miss · act today** label marks severe diseases where guidance asks for same-day action; it is a warning, not a probability. The evidence is shown in separate blocks:
  - outbreak report or endemic area;
  - dates and incubation;
  - symptoms;
  - exposures, vaccines and transits.

  Each card also shows red flags ("isolate first", "same-day malaria test") and suggested tests. Diseases set aside are listed with the reason, so the clinician can disagree.
- **Seasons and altitude.** Where the endemic reference lists transmission months for a country, a stay in season counts for the disease and a stay out of season counts against it. Towns high enough to have no malaria or dengue transmission are recognised from their altitude (see *Limitations*).
- **Follow-up questions.** The app suggests what to ask next, for example "did they leave the airport in Cairo?" or "any travel in the past 3 years?".
- **A map** of the route and the outbreak reports around it. City, region and country precision are drawn differently, so a rough location never looks exact.
- **Transparent sources.** Each report shows:
  - who published it (official agency, government travel advice or news);
  - the source's own alert level;
  - whether it is still active;
  - how its place was found;
  - when each source was last checked.
- **Private by design.** No patient data is stored, logged or sent anywhere, and no AI language model is used.
- **A note for the patient record.** It contains the route, flags with their reasons, suggested tests and dated sources. You can copy it as text or download it as a PDF; it is built in memory and never saved.
- **A worldwide outbreak map.** It shows every report in the database without a patient, and can be filtered by disease, publisher, status and period.
- **A guided demo** for a three-minute presentation. In seven steps it walks down the page like a clinician: the patient, the route with its Cairo stopover, prevention and exposures, Assess risk, a potential exposure to falciparum malaria marked *act today*, the route on the map and the note for the record.
- **English and Spanish** interface.
- **Free to run.** The whole system uses free data sources, open-source software and free hosting.

![The travel step of the guided demo, with the Cairo transit and the step bar](docs/images/form.jpg)

![Results: one card per disease with its evidence blocks, next to the "Must not miss" flags and the questions to ask](docs/images/results.jpg)

![Worldwide outbreak map with the P. falciparum risk layer](docs/images/world.jpg)

## The app at a glance

A bar at the top of every page switches between three pages and the interface language (English or Spanish). The sidebar holds the guided demo, the synthetic demo patients, advanced settings and the **data freshness** of each source.

| Page | What it shows |
|---|---|
| **Overview** (home) | The figures that matter at a glance: reports published in the last 30 days, diseases and countries with reports in the last 90 days (each with a 12-week trend) and how many sources are up to date. Below them are a live map of active reports, reports by disease and by publisher, the latest reports, and a shortcut to start an assessment. |
| **Patient assessment** | The consultation form in four numbered steps: patient, travel (every stopover), prevention and exposures, and risk assessment. A step bar at the top shows which steps are complete and how many answers each one still needs, and jumps to any step. After **Assess risk**, the results sit on the left. The case summary, with the route as a timeline, the "Must not miss" flags and the questions still to ask, stays visible on the right. |
| **Worldwide outbreak map** | Every report in the database, without a patient. It can be filtered by disease, publisher, status and period, and can show the malaria risk maps at about 5 km detail. |

![Overview: live map of active reports, by disease and by publisher](docs/images/overview-map.jpg)

**Source freshness.** Each source in the sidebar shows when it was last checked and a coloured state: green *Up to date* (checked in the last 12 hours), amber *Late* (12–24 hours: at least one scheduled run was missed), red *Out of date* (over 24 hours), *Last run failed*, or *Never updated*. If any source is out of date, the page also shows a warning banner.

**Design.** The interface uses a navy, teal and warm-sand palette with a marigold accent. Result colours are kept apart from the brand colours and mean the same thing everywhere: coral red for *Potential exposure identified*, amber for *Possible epidemiological match* and *Insufficient information*, slate for *No matching alert*. Body text is DM Sans, headings are Plus Jakarta Sans, and large titles and numbers are Barlow Condensed. All fonts are self-hosted, so no font service sees who uses the app. Text meets WCAG AA contrast (secondary text 7:1 on white, text on navy at least 8:1), and no text that carries information is smaller than about 14.5 px. Animations switch off when the operating system asks for reduced motion.

## How it works

```mermaid
flowchart LR
    S["Official sources<br/>WHO · CDC · ECDC · UK FCDO"] -->|"about every 6 h<br/>(GitHub Actions)"| C["Part A: collector<br/>disease + place extraction"]
    C --> D[("data/alerts.db<br/>SQLite")]
    D --> R["Risk engine<br/>rules + endemic areas"]
    P["Clinician's form<br/>(kept in memory only)"] --> R
    R --> A["Part B: web app<br/>flags · questions · map"]
```

### Part A: outbreak alert collector (`src/outbreak_collector/`)

A scheduled job reads the four official sources roughly every 6 hours. For each report it works out **which disease** (from a reference table of 29 diseases) and **where** (country, region or city), and stores the result in `data/alerts.db`.

- Places are found using GeoNames and spaCy. Each location records how it was found, so the app can say "country stated by the source" or "region identified in the text".
- Reports are never deleted. They are marked active, closed, historical or unknown, and running the job twice never creates duplicates.
- The job commits only the alert database files. If another run pushed in the meantime, it pulls and retries the push a few times, so a collection is not lost.
- Each source is fetched separately: one failing website does not stop the others, and the failure is recorded as that source's state.

Full details are in [docs/collector.md](docs/collector.md): sources, the database, geolocation rules, configuration and the schedule.

### Part B: clinician web app (`streamlit_app.py`, `src/travel_triage/`)

A Streamlit app that runs the risk engine on the patient's record. For every disease and every place on the route, the engine asks four questions and shows each answer as a reason:

1. **Link:** is there an outbreak report or an endemic area here?
2. **Timing:** did the symptoms start within the incubation period?
3. **Symptoms:** do the symptoms fit this disease?
4. **Modifiers:** do exposures, vaccines or airport-only transits change the picture?

All rules and thresholds are plain data in `config/`, so a clinician can review them without reading Python.

More detail:
- [docs/risk-engine.md](docs/risk-engine.md): the rules, and how to read a report.
- [docs/clinician-app.md](docs/clinician-app.md): the page, section by section, plus the demo patients and the code layout.

## Quick start

Use a **virtual environment**, which is a private folder of packages for this project. Installing into the system Python can mix in old versions; for example, an old NumPy breaks Streamlit's tables.

**macOS / Linux**

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py      # opens http://localhost:8501
```

**Windows (PowerShell)**, from the repository folder:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
streamlit run streamlit_app.py
```

If you use conda instead, run `conda create -n travel-triage python=3.12` and `conda activate travel-triage`, then the same `pip install` and `streamlit run` lines. Next time, you only need the activate line and `streamlit run`.

To try the app, press **Start guided demo** in the sidebar. Or choose a **demo patient**, press *Load demo* and then **Assess risk**.

To run the tests (offline): `pytest -q`. To run the collector yourself, see [docs/collector.md](docs/collector.md#usage).

## Deploy for free (Streamlit Community Cloud)

1. Go to <https://share.streamlit.io>, sign in with GitHub and choose *Create app*.
2. Select repository `danielaccarvajall/travel_triage`, branch `main` and main file `streamlit_app.py`.
3. Deploy.

Streamlit Cloud installs `requirements.txt` (the app's packages only) and reads `data/alerts.db` from the repository. The collector refreshes that file about every 6 hours, so the deployed app picks up new reports on its own.

## Privacy

- **No patient database.** What the clinician types lives only in the browser session's memory and disappears when the tab is closed. It is never written to disk, the repository or GitHub Actions logs.
- **No external calls with patient data, and no language model.** Places are looked up in a local GeoNames file, not a web geocoder.
  - By default the maps are drawn offline from local country borders, with no outside request. An optional background (Esri World Light Gray Canvas, labelled in English) can be switched on; it reveals only the map area being viewed.
- **Logging is minimal.** Streamlit usage statistics are switched off and its logger records only warnings.
- **The collector handles only public information.** Its scheduled job commits nothing but the alert database files.
- For real clinical use, run the app inside the hospital network rather than on a public cloud.

## Data sources and licences

| Source | Used for | Licence |
|---|---|---|
| WHO Disease Outbreak News | outbreak reports | © WHO, cited |
| CDC Travel Health Notices | travel notices (levels 1–4) | US public domain |
| ECDC public health events | outbreak reports | CC BY 4.0 |
| UK FCDO foreign travel advice (GOV.UK) | context only, never counted as an outbreak | Open Government Licence v3 |
| GeoNames | place names and coordinates | CC BY 4.0 |
| Natural Earth | country borders, header map | public domain |
| Esri World Light Gray Canvas | optional map background | Esri terms of use, with attribution (© Esri, HERE, Garmin, © OpenStreetMap contributors, GIS User Community) |
| Plus Jakarta Sans, DM Sans and Barlow Condensed typefaces | interface fonts | SIL Open Font Licence 1.1 |
| Illustrations in `static/img/art/` (microbes, syringe, route check) | Overview header and call-to-action card | original artwork drawn for this project; no third-party rights |
| Tabler Icons | interface icons | MIT |

Incubation periods, symptoms, tests and red flags come from `config/disease_reference.csv`, which was checked against CDC and WHO. Endemic areas (`config/endemic_areas.toml`) are a provisional, country-level simplification of CDC Yellow Book and WHO information; `config/local_areas.toml` adds city-level exceptions and transmission areas (altitude, CDC "none in ..." city lists), also provisional.

## Limitations and future work

**Limitations**
- The rules are deliberately simple and have **not been clinically validated**.
- Endemic areas are country-level and provisional, refined town by town in this order:
  1. about 40 hand-checked places (`config/local_areas.toml`), for example no malaria or dengue in Bogotá (about 2,600 m) but malaria on the Pacific coast around Buenaventura;
  2. altitude, for every town over 1,000 people, using its GeoNames elevation;
  3. world risk maps at about 5 km (`config/risk_grids.toml`). The Malaria Atlas Project parasite-rate maps for P. falciparum and P. vivax (CC BY 4.0) are read at every town by `.github/workflows/local-risk.yml` and saved in `data/local_risk.csv.gz`. The same maps can be shown as layers on the worldwide map. The "no local transmission" thresholds are provisional. Maps of the Aedes mosquitoes (dengue, Zika, chikungunya) are configured, but no public download has been found yet, so those diseases still use steps 1, 2 and the country list.

  Where none of these applies, the app says "endemic in parts of the country".
- Places are extracted from the report text automatically and can be wrong. The app always shows how each place was found.
- All current sources are in English, and all are official publishers. News is supported by the data model (it would be labelled *news (unverified)*, lower confidence) but no news crawler is connected yet.
- Seasonality is applied only where the reference lists months for a country; elsewhere the season is not used.
- Scheduled GitHub runs can start late, so the app shows the real time of each source's last check.

**Future work**
- More sources: ReliefWeb, BEACON, ProMED and national health agencies, labelled by publisher.
- Full sub-national endemic maps (for example, malaria by region), beyond the city list.
- Clinical review of the rules with infectious-disease specialists.
- More interface languages. Adding one is a translation of a single JSON file.
- A hospital-hosted deployment linked to local guidelines (UKHSA, NaTHNaC).

## Reliability and roadmap to production

- **Monitoring.** After each collection, and separately every ~3 hours, a health check looks at every source. If a source fails or the data is more than 24 hours old, a GitHub issue opens and e-mails the owner; it closes itself when the problem is gone. The app shows a "data may be out of date" banner in the same situation.
- **Source changes.** A weekly live test against the real websites opens an issue if a source changes its format.
- **Quality.** Every pull request runs lint (ruff) and the offline tests. Dependabot proposes dependency and security updates weekly.
- **Privacy guards.** Automated tests fail the build if the app logs, caches or puts patient input in URLs.

The prototype is free and public on purpose. Running it in a hospital would need hosting inside the hospital network with NHS sign-in, managed PostgreSQL with backups, a DPIA under UK GDPR, a clinical safety case, clinical validation of the rules by infectious-disease specialists and an epidemiologist, and a named owner with an on-call rota. See [docs/architecture.md](docs/architecture.md) for the full roadmap and [CONTRIBUTING.md](CONTRIBUTING.md) for how to contribute.

## Repository layout

| Path | What |
|---|---|
| `src/outbreak_collector/` | Part A: connectors, enrichment, storage, CLI |
| `.github/workflows/` | scheduled collection, health checks, live source checks, CI |
| `streamlit_app.py` | Part B: the interface |
| `src/travel_triage/` | Part B: risk engine, follow-up questions, validation, map, translations |
| `config/` | disease reference table, rules, endemic areas, demo patients |
| `data/` | alert database (public data), gazetteer, country borders |
| `docs/` | technical reference and screenshots |
| `tests/` | offline tests for both parts |
