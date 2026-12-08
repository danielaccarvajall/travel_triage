# Part B: clinician web app (reference)

Back to the [README](../README.md).

## What the clinician sees

A bar at the top switches between three pages: **Overview** (surveillance map, key figures, latest reports, signals to verify), **Patient assessment** and **Worldwide outbreak map**. It also holds the language selector. The sidebar holds the guided demo, the demo patients, advanced settings and when each source was last checked. The README has screenshots of each page.

### Before Assess risk: the intake form

1. **Patient**: age, sex, pregnancy, relevant medical history, symptoms, other symptoms (free text), onset date.
2. **Travel**: a table with every place in order, stays and transits, dates and "left the airport?". **Quick add a place** finds a town, region or country in the local gazetteer, and **Map precision** shows whether each row is placed at a town, a region or only the country.
3. **Prevention and exposures**: vaccines, malaria prophylaxis, exposures.

A step bar shows which steps are complete. Nothing is assessed until **Assess risk** is pressed. The required fields (marked \*) are then checked by `src/travel_triage/validation.py`: age, sex, symptoms, onset date, at least one place with arrival and departure dates, "left the airport?" for each transit, pregnancy for women aged 12 to 55, and a tick confirming that stopovers, vaccines and exposures were asked about. Anything missing is listed in plain words and the assessment does not run. A missing airport-exit answer is asked right there, with **Apply and reassess**.

The two free-text boxes are read by `src/travel_triage/freetext.py` (word lists in `config/free_text.toml`). Findings such as "low platelets" or "on prednisolone" appear in a **Found in the free text** panel and are used only after **Add selected and reassess**. See [free-text.md](free-text.md).

### After Assess risk: two panes

- **Left (about 40%)**: a read-only summary of the case with *Edit patient details*, and the synthetic **GP record** (HL7 FHIR R4, read by `fhir.py`): medications, blood results with reference ranges, conditions, past residence abroad and immunisations. Rows used by an alert are marked.
- **Right (about 60%)**: the **Travel Triage Card**:
  1. tier counts and the **Tier 1 · act today** box;
  2. the **travel and incubation timeline** (`timeline.py`) for Tier 1 and Tier 2 diseases, with **See all timelines** for the full disease-by-stop table;
  3. **Ask the patient**: follow-up questions (`followup.py`), with **Review airport stopovers**;
  4. one card per disease, grouped by tier (Tier 1 act today, Tier 2 consider in the differential, Tier 3 routine), all open. Each card shows its epidemiological category, evidence blocks, any **Resistance note** (`amr.py`), red flags, suggested tests and an **audit trail** (RECORD, TRAVEL and RULE lines);
  5. the diseases set aside, each with its reason.

Below both panes, at full width:
- the **patient route map** (`mapview.py`) with stays, transits and nearby reports;
- the **note for the patient record** (`report.py`), to copy, or download as UTF-8 text or a Unicode PDF made in memory with `fpdf2`.

### Other features

- **Worldwide outbreak map**: every report without a patient, filtered by disease, country, region, publisher, status and dates, with optional Malaria Atlas Project layers and a CSV export (`surveillance.py`). The form keeps its values when you switch pages.
- **Guided demo** (`tour.py`) walks down the page in seven steps (patient, route, prevention, Assess risk, results, map, note). Back and Next load each stage and scroll to it.
- **Languages**: English, Spanish, French, German, Italian, Polish, Simplified Chinese, Arabic (right to left) and Hindi. Every sentence lives in `src/travel_triage/locales/<language>.json`; clinical wording is in `locales/clinical/`. The seven newer languages are draft translations awaiting clinical review ([multilingual.md](multilingual.md)). Original report titles stay in their source language. Standalone labels use sentence case through `t.cap()`.

The look (colours, cards, type sizes) is in `assets/style.css` and `.streamlit/config.toml`.

Design assets are free and bundled, so the app makes no font or image requests to third parties:

| Asset | Licence | Where |
|---|---|---|
| Plus Jakarta Sans, DM Sans and Barlow Condensed typefaces (via Fontsource) | SIL Open Font Licence 1.1 | `static/fonts/` (served via `server.enableStaticServing`) |
| Tabler Icons (line icons, no emoji) | MIT | `assets/icons/` |
| Header world map | public domain (drawn from Natural Earth by `scripts/build_banner_art.py`) | `static/img/world.svg` |

## Demo patients (synthetic)

Dates are stored as "days before today" so the demos keep matching the live alert data.

**Main demo** (`config/demo_cases.json`, selected when the app opens): a nurse back from Goma (DR Congo), where she worked in a treatment centre and visited a bat cave, then Leticia in the Colombian Amazon, with an airside stopover in Addis Ababa. It shows "isolate now" from the haemorrhagic fever screen (fever 14 days after leaving Goma), falciparum malaria and dengue (avoid NSAIDs) in Tier 1, Oropouche fever from Leticia in Tier 2, the chloroquine resistance note for *P. vivax* from Colombia, the incubation timeline, and GP record checks (low platelets, ibuprofen) with their audit lines.

**Reference scenarios** (`config/brief_scenarios.json`, each with a GP record in `data/fhir/`, checked by `tests/test_brief_scenarios.py`):

| Scenario | Expected result |
|---|---|
| Fever after visiting family in Lagos | falciparum malaria in Tier 1 (no prophylaxis in the record), plus a haemorrhagic fever screen prompt that names Lassa fever |
| Fever, rash and joint pain after Thailand | dengue in Tier 1; the record shows an NSAID, so advise against it |
| Weight loss and a large spleen 9 months after Spain and Greece | visceral leishmaniasis in Tier 2 |
| Sepsis after starting prednisolone, 4 years after living in Bangladesh, eosinophilia | *Strongyloides* hyperinfection in Tier 1 |
| Cold symptoms after a weekend in Paris (negative control) | no disease flagged and no record alert |

**More cases** (tick **Show all demo patients** in **Advanced settings**):

| Demo | Shows |
|---|---|
| Fever after a funeral in Sierra Leone | malaria and Lassa fever |
| Fever and rash after Thailand and Bali | dengue missed in primary care (given ibuprofen); Zika alert in Indonesia, pregnancy question |
| Fever after visiting family in Lagos, stopover in Cairo | **incomplete on purpose**: the airport-exit answer is left open to try **Apply and reassess**. Once filled in: falciparum malaria (act today) with no prophylaxis; yellow fever lowered by vaccination |
| Cough four months after Spain | everything set aside by timing, "consider causes unrelated to travel" |
| Fever weeks after swimming in Lake Malawi | **incomplete on purpose** (Zanzibar departure date, vaccine check). Once filled in: schistosomiasis (Katayama); Ebola in Kenya excluded by timing |
| Pneumonia after Umrah | MERS from outbreak reports + camel contact |

## Files

| Path | What |
|---|---|
| `streamlit_app.py` | the interface only |
| `src/travel_triage/rules.py` | risk engine (link, timing, symptoms, modifiers) |
| `src/travel_triage/host_rules.py`, `fhir.py` | GP record reader and record and medication checks (`config/host_rules.toml`) |
| `src/travel_triage/amr.py` | resistance notes and CPE screening (`config/amr_reference.toml`) |
| `src/travel_triage/timeline.py` | travel and incubation timeline |
| `src/travel_triage/freetext.py` | free-text reader (`config/free_text.toml`) |
| `src/travel_triage/followup.py` | follow-up prompts |
| `src/travel_triage/validation.py` | required fields checked by "Assess risk" |
| `src/travel_triage/route_table.py` | travel table on the intake form |
| `src/travel_triage/mapview.py`, `grids.py` | Folium maps and town-by-town risk values |
| `src/travel_triage/places.py` | local gazetteer |
| `src/travel_triage/alerts.py`, `signals.py` | reads the collector's database and the signal register |
| `src/travel_triage/intelligence_view.py`, `events.py`, `event_clusters.py` | Outbreak Intelligence on the Overview page |
| `src/travel_triage/report.py` | note for the patient record (text and PDF) |
| `src/travel_triage/i18n.py`, `locales/` | translations |
| `src/travel_triage/reference.py` | loads the config files |
| `config/endemic_areas.toml`, `local_areas.toml` | endemic countries per disease (provisional) and hand-checked local exceptions |
| `config/risk_rules.toml` | thresholds and vocabularies |
| `scripts/build_banner_art.py` | draws the header world map |
| `scripts/build_app_geodata.py` | rebuilds `data/places.csv.gz` and `data/world_countries.geojson` |
