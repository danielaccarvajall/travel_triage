# Architecture, operations and roadmap to production

This document describes how Travel Triage is built today (a free, public prototype), how it is kept reliable and safe, and what would change to run it inside a hospital.

## 1. Components

```mermaid
flowchart LR
    subgraph Sources["Public sources"]
      W[WHO DON API]
      C[CDC notices]
      E[ECDC events + RSS]
      F[GOV.UK FCDO API]
    end
    subgraph Actions["GitHub Actions (scheduled)"]
      COL["collect.yml<br/>about every 6 h"]
      HL["health.yml<br/>about every 3 h"]
      LV["live-sources.yml<br/>weekly"]
    end
    Sources --> COL
    COL -->|commit| DB[("data/alerts.db<br/>SQLite")]
    DB --> HL
    HL -->|problem| ISS["GitHub issue<br/>+ e-mail to owner"]
    COL -->|problem| ISS
    LV -->|format changed| ISS
    DB --> APP["Streamlit app<br/>(risk engine, map)"]
    U["Clinician's browser<br/>(patient data in memory only)"] <--> APP
```

| Component | Code | Responsibility |
|---|---|---|
| Connectors | `src/outbreak_collector/connectors/` | One per source; fetch and parse, nothing else |
| HTTP client | `src/outbreak_collector/http.py` | robots.txt, per-host delays, retries |
| Enrichment | `src/outbreak_collector/enrich/` | Disease (dictionary) and place (GeoNames + spaCy) |
| Storage | `src/outbreak_collector/storage/` | SQLAlchemy; SQLite today, PostgreSQL by configuration |
| Health | `src/outbreak_collector/health.py` | Freshness and failure report |
| Risk engine | `src/travel_triage/rules.py` | Explainable rules over patient + alerts |
| Interface | `streamlit_app.py` | Form, results, map; no storage |

Design choices:

- **Each source is isolated.** A broken website fails only its connector; the run records the error and continues.
- **Parsing is a pure function.** Tests run on saved real responses, offline and in seconds.
- **Rules and reference data are files, not code**, so clinicians can review them.
- **The database is derived data.** It can always be rebuilt from the sources, which keeps backups and migrations simple.

## 2. Reliability

| Risk | What happens |
|---|---|
| A source is down or blocks us | The run continues with the other sources. `source_runs` records the error. The health check reports the source as failing, which opens a `data-health` issue. |
| A source redesigns its website | The weekly live test (`pytest -m live`) fails and opens a `source-changed` issue. Offline tests cannot see this, because they use saved pages. |
| A listing suddenly looks empty or half-empty | Nothing is marked as "no longer listed", because a broken page must not look like outbreaks ending. |
| GitHub skips or delays scheduled runs | Each collection run starts the next one itself after about an hour (`timer` job), and the hourly cron only restarts that chain if it stops. It can also be started by hand before a demo. A separate health workflow checks the committed data every ~3 hours. Data older than 24 hours opens an issue. The app shows a "data may be out of date" banner from `check_health()`. |
| ECDC rate-limits us | An 8-second pause per request applies. Partial results are kept, and failed detail pages are retried on the next run. |

Each issue is assigned to the repository owner, so GitHub e-mails them, and it closes itself when the check passes again. Locally, `python -m outbreak_collector health` prints the same report and exits with 1 on a problem.

**Promise to users:** each source is refreshed *about* every 2 hours (FCDO every 6). The app always shows the real time of each source's last successful check rather than promising a schedule.

## 3. Security and privacy

What is in place in the prototype:

- **No patient data at rest.** The form lives in the browser session's memory. There is no patient database and no file writes.
- **Automated guards** (`tests/test_privacy_guards.py`) fail the build if the app adds URL query parameters, `print`/logging, or a shared cache that takes input.
- **Input limits** on free-text fields (100 characters for place names, 500 for free text) reduce abuse and accidental pasting of whole records.
- **No third-party calls with patient data.** No language model. Place look-ups are local. Map tiles reveal only the map area.
- **Supply chain.** Dependabot proposes updates for Python packages and GitHub Actions weekly, including security fixes. CI runs on each update before merging.
- **Repository protection.** Changes reach `main` only through reviewed pull requests with green CI. The data job commits only the two public data files and refuses anything else.

## 4. Performance and scale

- The app reads the alert database once and caches it for 15 minutes (`st.cache_data`). The cache holds only public data, and patient input is never cached. Reference tables and the gazetteer load once per server.
- The database is small: hundreds of alerts and a few MB. A risk assessment is in-memory rule evaluation over this data and takes milliseconds.
- **More users:** Streamlit runs one session per browser. A single small server handles a department. For a whole trust, run several app instances behind the hospital's load balancer; they can all read the same database.
- **More data or writers:** set `TT_DATABASE_URL=postgresql+psycopg://...` and `pip install .[postgres]`. The SQLAlchemy layer generates PostgreSQL SQL with no code change. The collector then runs as a scheduled job (cron or Kubernetes CronJob) next to the database instead of committing to git.

## 5. Roadmap to production

The prototype is deliberately free and public. Before real clinical use, the following would change.

| Area | Prototype | Production (NHS trust) |
|---|---|---|
| Hosting | Streamlit Community Cloud | Inside the hospital network or the trust's approved cloud tenancy, not exposed to the internet |
| Sign-in | None (demo) | NHS login / NHS Care Identity Service 2 (CIS2) or the trust's single sign-on; access limited to clinical staff |
| Data store | SQLite file in git | Managed PostgreSQL with automated daily backups and tested restores; the collector writes to it directly |
| Scheduling | GitHub Actions | Trust scheduler (cron / Kubernetes CronJob) with the same health check wired to the IT on-call alerting |
| Monitoring | GitHub issues + e-mail | Trust monitoring (uptime, error rates, data freshness), with a named owner and on-call rota |
| Information governance | No patient data stored | Data Protection Impact Assessment (DPIA) under UK GDPR, Caldicott Guardian sign-off, DTAC (Digital Technology Assessment Criteria) |
| Clinical safety | Synthetic demo only | DCB0129 / DCB0160 clinical safety case with a Clinical Safety Officer; hazard log |
| Medical device status | Decision support prototype | MHRA assessment of whether it is software as a medical device |
| Clinical content | Checked against CDC/WHO pages | Rules and endemic areas reviewed and signed off by infectious-disease specialists and an epidemiologist; linked to UKHSA / NaTHNaC guidance; versioned with a review date |
| Validation | Unit tests, demo cases | Retrospective evaluation on anonymised cases, then a supervised pilot measuring missed diagnoses and alert fatigue |
| Accessibility | Basic | WCAG 2.2 AA audit |
| Ownership | Project team | Named product owner (clinical lead), technical owner, and support process |

Suggested order: clinical validation and DPIA first, because they decide whether the tool is useful and lawful. Then hosting with sign-in inside the network. Then monitoring and the on-call process.
