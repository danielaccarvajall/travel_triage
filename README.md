# <img src="static/img/brand/logo-horizontal.png" alt="Travel Triage: don't miss what they brought home" height="90">

## Every trip, checked against today's outbreaks.

**Travel-related infection prompts for clinicians: the patient's route, current outbreak reports, endemic risks and the GP record in one place.**

A clinician in Accident and Emergency (A&E) or general practice sees an unwell returning traveller. They enter the route and symptoms during the consultation. Travel Triage checks them against official outbreak reports, collected automatically several times a day, against endemic areas, and against the patient's GP record (medications, blood results, past travel). It returns a **Travel Triage Card**: what to act on today, what to keep in the differential diagnosis, and why, with every flag traced back to its evidence.

**Live demo:** <https://travel-triage.streamlit.app> (synthetic patients only; the first load can take a minute while the free server wakes up).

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

A bar at the top switches between **Overview**, **Patient assessment** and **Worldwide outbreak map**. The language selector offers English, Spanish, French, German, Italian, Polish, Simplified Chinese, Arabic and Hindi. The sidebar holds the guided demo, the synthetic demo patients, advanced settings and source freshness.

### Overview (home page)

- **Key figures:** reports published in the last 30 days, diseases and countries with reports in the last 90 days, each with a 12-week trend, and how many sources are up to date.
- **An interactive surveillance map** of active reports and reports with unspecified status from the last 90 days, with report counts by disease and publisher.
- **Outbreak Intelligence** groups potentially related reports by pathogen, geography and publication date. Use the filters and evidence details to inspect the candidate groups and original sources. The dashboard is available in all nine interface languages. Candidate groups still need review, and multiple publishers may be reporting the same underlying evidence.
- **Latest reports** links to the original publications and shows localised country names. **Signals to verify** lists separately curated reports from local news and other sources, with publication dates, reported locations, links and review status.

![Overview map, reports by disease and by publisher](docs/images/overview-map.jpg)

#### Signals to verify

Maintainers add public leads through GitHub pull requests. The initial entries come from 1News, WCAX and DTiNews. A reviewer checks the original report and independent evidence, then records a name or handle, review date, rationale and an evidence link when available. Leads can be **Awaiting verification**, **Corroborated by a reviewer** or **Dismissed by a reviewer**. Corroboration requires a separate evidence link. [Signal register](config/outbreak_signals.json)

The register is updated manually. Its entries stay separate from outbreak counts, maps, surveillance exports and patient assessments. [Reviewer workflow](docs/collector.md#reviewing-early-signals)

### Patient assessment

**1. The intake form** has four steps: the patient (age, sex, pregnancy, history, symptoms, onset date), travel (every place with dates, including airport-only transits), prevention and exposures, and the risk assessment.
- A step bar shows which steps are complete and how many answers each one still needs.
- In the travel table, **Quick add a place** finds a town, region or country as you type (from the place list stored with the app, so nothing typed leaves the server) and adds it as a row. **Type** (stay or transit) is required; **Left airport?** shows N/A for stays and must be answered for transits. Under the table, **Map precision** shows whether each row is placed at a town, a region or only the whole country.
- **Free text is read too.** If the clinician writes "low platelets", "on prednisolone" or "no vaccines" in *Relevant medical history* or *Other symptoms*, a **Found in the free text** panel offers those findings. Nothing is used by the rules until the clinician selects **Add selected and reassess**; **Keep as text only** leaves the text as a note. It is read inside the app with English word lists and negation rules ("no rash"), not a language model, so nothing is sent anywhere. [How the free text is read](docs/free-text.md)
- **Assess risk** checks required fields. If the airport-exit answer is missing, the app asks about that stop directly below the missing-information message. Choose **Yes** or **No** and select **Apply and reassess** to update the itinerary and rerun the assessment once all required information is complete. An unknown answer leaves the question open.

![The travel step of the guided demo, with the Cairo transit](docs/images/form.jpg)

**2. After Assess risk, the page splits into two panes.**

- **Left (about 40%): the case and the GP record.** A read-only summary of every answer, with an *Edit patient details* button, and under it the patient's **GP record**: a synthetic Summary Care Record in HL7 FHIR R4 format (Health Level Seven, Fast Healthcare Interoperability Resources, release 4), read automatically. It lists medications, blood results with reference ranges, conditions, travel or residence abroad and immunisations. Rows used by a flag are marked, so the clinician can see which part of the record mattered.
- **Right (about 60%): the Travel Triage Card**, in reading order:
  1. tier counts;
  2. the **Tier 1 · act today** box;
  3. the **travel and incubation timeline** described below.
  4. **Ask the patient**, with remaining questions such as travel in the past three years. Use **Review airport stopovers** to revise a transit answer in place. After reassessment, the card shows any disease category or urgency tier changes.
  5. every result card, grouped by tier;
  6. the diseases set aside, each with the reason, so the clinician can disagree.

![The Travel Triage Card next to the case summary](docs/images/results.jpg)

The **travel and incubation timeline** answers one question per disease: *could the patient have caught it on this trip, given when the symptoms started?*

- **Travel dates** lists each stay or transit in itinerary order next to the symptom onset date, and marks missing dates and dates inferred from a neighbouring stop.
- **Incubation chart**: each row has two lanes on a logarithmic scale from 1 day to 50 years. The amber lane is the disease's published incubation period (plus the timing margin the rules use); the teal lane is the patient's possible exposure, from leaving a place to symptom onset. Where they overlap, a green band shows that the timing fits. A chip on each row gives the verdict in words (*Timing fits*, *Too soon for incubation*, *Longer ago than incubation*), and the 21-day travel screen is drawn as a dotted line.
- To keep the card short, it shows the Tier 1 and Tier 2 diseases. **See all timelines** opens the full table: every flagged disease against every stop, grouped by tier.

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

**Antimicrobial resistance.** When a flagged disease was matched to a country with known resistance, its card shows a *Resistance note*: what is known and what to do differently, for example artemisinin partial resistance after Rwanda (repeat blood films daily), rapid tests that miss falciparum in the Horn of Africa (rely on blood films) or XDR typhoid after Pakistan (agree the antibiotic with microbiology). Each note shows its source and year, because resistance data are published yearly by country, not in real time. Matched reports whose title mentions resistance (XDR, MDR) are listed with their publisher type, a hospital stay abroad in the last 12 months adds a Tier 2 prompt for CPE screening (UKHSA), and the world maps outline the countries in the table in violet. The table is plain data in `config/amr_reference.toml`. [Details](docs/risk-engine.md#antimicrobial-resistance-notes-and-cpe-screening)

**Audit trail.** Every alert lists exactly why it fired, one line per piece of evidence:
- **RECORD**: the field of the GP record, with its FHIR resource identifier (for example a MedicationStatement or a blood result coded in LOINC, Logical Observation Identifiers Names and Codes);
- **TRAVEL**: the place and the time between leaving it and the first symptoms;
- **RULE**: the rule applied, with its source.

![The GP record next to a Tier 1 alert and its audit trail](docs/images/record-audit.jpg)

**3. Map and clinical note.** Both appear at full width below the card.

- The **patient route map** shows stays, transits and nearby reports. Its legend explains report location precision, publisher colours and route symbols.
- The **note for the patient record** includes the route, results, tiers, reasons, suggested tests and dated sources. Copy or download the note as UTF-8 text, or download a Unicode PDF. The app generates exports in memory.

### Multilingual input and display

- Country names are localised with Babel and stored as ISO codes. A local GeoNames alternate-name index matches city and first-level region names. Changing languages keeps the structured answers and itinerary in place. The report search recognises disease aliases in all nine supported languages.
- The app localises structured symptoms, exposures, disease names and clinical explanations. Arabic uses right-to-left layout, and the browser uses device fonts for supported non-Latin scripts. PDFs bundle Noto fonts for Latin, Arabic, Devanagari and Simplified Chinese text.
- The seven newer clinical translations are marked as drafts in assessments and exports. Original report titles and free-text notes retain their source language. [Language coverage and clinical review](docs/multilingual.md)

### Demo patients (all synthetic)

The sidebar offers two groups:
- **Main demo**, selected when the app opens: the showcase case described below, ready to load.
- **Reference scenarios (5)**, each with a synthetic GP record in `data/fhir/`: fever after visiting family in Lagos (malaria and a Lassa fever screen); fever, rash and joint pain after Thailand (dengue, avoid NSAIDs); weight loss and a large spleen 9 months after hiking in Spain and Greece (visceral leishmaniasis); abdominal pain and sepsis after starting steroids, 4 years after living in rural Bangladesh (*Strongyloides*); and a **negative control**, cold symptoms after a weekend in Paris, which should stay quiet. `tests/test_brief_scenarios.py` checks the expected result of each one on every change.

The **showcase case** (Main demo) is a nurse back from Goma (DR Congo), where she worked in a treatment centre and visited a bat cave, and then Leticia in the Colombian Amazon, with an airside stopover in Addis Ababa. One case shows the route map across two continents, "isolate now" from the haemorrhagic fever screen (fever 14 days after leaving Goma), falciparum malaria and dengue in Tier 1, Oropouche fever from Leticia in Tier 2, the chloroquine resistance note for *P. vivax* from Colombia, the incubation timeline, and GP record checks (low platelets, ibuprofen) with their audit lines.

Six more cases are hidden from the sidebar to keep the demo simple; tick **Show all demo patients** in **Advanced settings** to list them under **More cases**: malaria and Lassa fever after a funeral in Sierra Leone, missed dengue after Thailand and Bali, the Lagos route with a Cairo stopover (the airport-exit answer is left open so you can try **Apply and reassess**), a cough four months after Spain, fever after swimming in Lake Malawi, and pneumonia after Umrah.

Dates are stored as "days before today", so the demos keep matching the live alert data.

### Worldwide outbreak map and dashboard

- Browse public reports with a mapped location and a recognised disease independently of patient assessment.
- Filter by disease, country, reported region, reporting organisation, publisher type, status and publication dates. Search disease aliases and original report titles.
- See filtered totals for reports, diseases, countries, regions and reports with city- or region-level locations. These are publication and location counts. Several reports can cover a single outbreak.
- The map legend explains city, region and country markers and publisher colours. Optional *P. falciparum* and *P. vivax* layers show Malaria Atlas Project estimates at about 5 km resolution, with source, year, licence and scale.
- Open the original reports and see publication dates, publisher updates, the last time the collector saw a report and reported end dates where available. Download filtered report metadata as CSV, with one row per matching location and a shared ID for rows from the same report.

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
    S["Official sources<br/>WHO · CDC · ECDC · PAHO<br/>UKHSA · NaTHNaC · UK FCDO"] -->|"about every hour<br/>(GitHub Actions)"| C["Part A: collector<br/>disease + place extraction"]
    C --> D[("data/alerts.db<br/>SQLite")]
    D --> R["Risk engine<br/>rules + endemic areas<br/>+ record checks"]
    D --> V["Outbreak dashboard"]
    H["Public reports<br/>human review in GitHub"] --> U["Overview<br/>Signals to verify"]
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

**Try it.** Start the guided demo or load the Lagos case with the Cairo stopover from **More cases** (tick **Show all demo patients** in **Advanced settings**) to try the inline follow-up. On **Overview**, expand **Signals to verify** below the latest reports to open the three public reports.

**Tests** run offline, with the virtual environment active: `pytest -q`. To run the collector yourself, see [docs/collector.md](docs/collector.md#usage).

**Deploy for free** on Streamlit Community Cloud:
1. Go to <https://share.streamlit.io> and choose *Create app*.
2. Select this repository, the `main` branch and the file `streamlit_app.py`.

The deployed app reads `data/alerts.db` and `config/outbreak_signals.json` from its selected branch.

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

- **Built by a small team with varied backgrounds.** The team has no epidemiologist, clinician or software engineer. The rules were written from public guidance and have **not been clinically validated**; the code has not had an independent security or software review. Both are listed as requirements in the roadmap below.
- **The GP record is simulated.** The app reads synthetic FHIR R4 files from `data/fhir/`; it is not connected to any real record system.
- **Free text is read by keyword, in English only.** The two free-text boxes are read on the device with a word list and simple negation rules ("no rash", "denies fever"), not a language model. Findings are offered to the clinician and used only once added. It can miss unusual wording, and a negation word before a list negates the whole list. Voice intake is not built. [How the free text is read](docs/free-text.md)
- **Endemic areas are refined town by town**, in this order:
  1. hand-checked places, such as Bogotá (about 2,600 m, no malaria or dengue) versus the Pacific coast around Buenaventura (malaria);
  2. altitude, for every town of over 1,000 people;
  3. malaria risk maps at about 5 km.

  No public map of the dengue mosquitoes has been found yet, so dengue, Zika and chikungunya use steps 1 and 2 and the country list. Elsewhere the app says "endemic in parts of the country".
- Seasonality is applied only where transmission months are listed for a country.
- Places are extracted from report text automatically and can be wrong; the app always shows how each place was found.
- The seven automated connectors fetch agency reports or travel advice. Local news leads are curated manually. Coverage varies with what publishers report and what reviewers can corroborate.
- Scheduled GitHub runs can start late or be skipped, so the app shows the real time of each source's last check.

## Reliability and roadmap to production

**Already in place**
- **Monitoring.** After each collection, and every ~3 hours, a health check looks at every source. If one fails or its data is over 24 hours old, a GitHub issue opens and e-mails the owner; it closes itself when the problem is gone.
- **Source changes.** A weekly live test against the real websites opens an issue if a source changes its format.
- **Risk maps.** A monthly workflow rebuilds the local risk layers.
- **Quality.** Every pull request runs Ruff and the offline tests. Coverage includes the reference scenarios, multilingual input and risk equivalence, Unicode exports, the exposure timeline, transit reassessment and signal review. Dependabot proposes dependency and security updates weekly.
- **Privacy guards.** Tests fail the build if the app logs, caches or puts patient input in URLs.

**Next steps for the prototype**
- Extend the free-text reader: more languages, typing errors, family history ("her son had a fever"), and a review of the word lists by clinicians.
- More sources: ReliefWeb, BEACON, ProMED and national agencies, labelled by publisher.
- Pilot a daily check of one external feed for new signals, with human review before publication.
- Sub-national endemic maps for more diseases.
- Native-speaking clinical review of the draft translations.
- Antimicrobial resistance: add MDR/RR-TB and gonorrhoea, sub-national malaria resistance from the WHO Malaria Threats Map study sites, and country resistance rates from WHO GLASS and ECDC EARS-Net, chosen with a microbiologist.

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
| `config/` | disease reference, rules, record checks, endemic and local areas, collection schedule, public signal register, demo patients and reference scenarios |
| `data/` | alert database (public data), synthetic GP records (`fhir/`), gazetteer, country borders, local risk values |
| `scripts/` | rebuild the gazetteer, risk layers, header art and synthetic GP records |
| `static/`, `assets/` | fonts, logo, illustrations, icons and the stylesheet |
| `docs/` | technical reference and screenshots |
| `tests/` | offline tests for both parts |

## Copyright

Copyright © 2026 The Travel Triage team. All rights reserved. This repository is public for evaluation and demonstration only; see [LICENSE](LICENSE). Third-party data keeps its own licence (see [Data sources and attribution](#data-sources-and-attribution)).
