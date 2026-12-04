# Contributing to Travel Triage

Thank you for helping. This page explains how to set up the project, how changes reach `main`, and the few rules that keep it safe for clinical use.

## 1. Set up

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev,app]"
python -m spacy download en_core_web_sm   # only needed to run the collector
```

Check that everything works:

```bash
pytest -q            # offline tests, about 10 seconds
ruff check .         # lint
ruff format --check .
streamlit run streamlit_app.py
```

## 2. Make a change

1. Create a branch from an up-to-date `main`: `git switch main && git pull && git switch -c short-description`.
2. Make the change, with a test. Every bug fix gets a test that failed before the fix.
3. Run `ruff format .`, `ruff check .` and `pytest -q`.
4. Push the branch and open a pull request. Explain **what** changed and **why** in plain words.
5. CI must be green (lint, tests and collector-tests) and one person must review before merging. Use **Squash and merge** so each change is one commit on `main`.

`main` is protected: nobody pushes to it directly, except the scheduled data job, which only updates `data/alerts.db` and `data/alerts.geojson`.

## 3. Where things live

| I want to... | Look at |
|---|---|
| Add an outbreak source | `src/outbreak_collector/connectors/` (one class per source; see `docs/collector.md`) |
| Change how a disease is recognised | `config/disease_aliases.toml` |
| Change incubation periods, symptoms, tests | `config/disease_reference.csv` |
| Change a risk rule or threshold | `config/` and `src/travel_triage/rules.py` (see `docs/risk-engine.md`) |
| Change interface text or add a language | `src/travel_triage/locales/*.json` |
| Understand the whole system | `docs/architecture.md` |

## 4. Rules that are not negotiable

- **No real patient data**, ever: not in code, tests, issues, screenshots, logs or commits. Use the synthetic demo patients in `config/demo_cases.json`.
- **The app must not log, cache or put patient input in URLs.** `tests/test_privacy_guards.py` checks this automatically; do not weaken it.
- **Clinical content needs a source.** Any change to incubation periods, endemic areas or rules must cite CDC, WHO, UKHSA or a peer-reviewed reference in the pull request, and should be reviewed by a clinician.
- **Respect the sources.** Keep the polite HTTP client (robots.txt, delays, retries). Do not add a source whose terms forbid automated use.

## 5. Tests

- `pytest -q` runs the offline suite. Source parsers are tested against saved real responses in `tests/fixtures/sources/`.
- `pytest -m live` contacts the real websites. It runs every Monday in GitHub Actions and opens an issue if a source changed its format. When that happens, save a fresh copy of the page into `tests/fixtures/sources/`, update the parser and its test.
- **Name a test file `test_app_*.py` if it imports anything from the app** (for example `travel_triage.mapview`, Streamlit or Folium). The hourly data collection installs only the collector and skips files with that prefix; any other name makes the collection fail and stop saving new data. The `collector-tests` CI job checks this on every pull request.

## 6. When something breaks

The scheduled jobs open a GitHub issue labelled `data-health` (data older than 24 hours, or a source failing) or `source-changed` (weekly live check failed), assigned to the repository owner. The issue closes itself once the problem is gone. `python -m outbreak_collector health` shows the same report locally.

## 7. Style

- British English in everything users read.
- Small functions with a docstring that says *why*, not only *what*.
- Prefer plain data files in `config/` over constants in code when a clinician might want to review the value.
