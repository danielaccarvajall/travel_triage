# Part B: clinician web app (reference)

Back to the [README](../README.md).

## What the clinician sees

One page, top to bottom, in the order of a consultation. The clinician first fills in a form:

1. **Patient**: age, sex, pregnancy, history, symptoms, onset date.
2. **Travel**: a table with every place in order, stays and transits, dates, and "left the airport?".
3. **Prevention and exposures**: vaccines, malaria prophylaxis, exposures.

Nothing is assessed until **Assess risk** is pressed. The required fields (marked \*) are then checked by `src/travel_triage/validation.py`: age, sex, symptoms, onset date, at least one place with arrival and departure dates, "left the airport?" for each transit, pregnancy for women aged 12 to 55, and a tick confirming that stopovers, vaccines and exposures were asked about. Anything missing is listed in plain words and the assessment does not run, so the questions most often forgotten cannot be skipped. While the form is empty, the right-hand panel explains the three steps and lists what is often forgotten in a travel history.

After a complete form is submitted:

4. **At a glance**: counts of *potential exposure identified*, *possible epidemiological match* and *no match found*, and the **Must not miss · act today** items.
5. **Ask the patient**: follow-up questions that remain (for example older travel).
6. **Results**: one card per disease with its key reasons, suggested tests and a *Details* panel listing every reason, the reports used and disease-specific questions.
7. **Map**: the route, with outbreak reports around it.

Below the map are:
- the diseases set aside;
- **Note for the patient record** (`src/travel_triage/report.py`): a structured summary to copy, or download as a PDF made in memory with `fpdf2`;
- the source update times;
- *How it works*.

The sidebar has two more features:
- **View** switches to the **worldwide outbreak map**, which shows every report without a patient and can be filtered by disease, publisher, status and period. The form keeps its values when you switch views.
- **Guided demo** (`src/travel_triage/tour.py`) walks down the page in seven steps (patient, route, prevention, Assess risk, results, map, note) for a three-minute presentation. Back and Next load each stage, and the page scrolls to the part being discussed.

The interface is available in **English and Spanish** (sidebar). Every sentence lives in `src/travel_triage/locales/<language>.json`, so adding a language is a translation job: copy `en.json` and translate the values. Disease names, tests and red flags come from the reference table and stay in English. The look (colours, cards, larger type) is in `assets/style.css` and `.streamlit/config.toml`.

Design assets are free and bundled, so the app makes no font or image requests to third parties:

| Asset | Licence | Where |
|---|---|---|
| Plus Jakarta Sans, DM Sans and Barlow Condensed typefaces (via Fontsource) | SIL Open Font Licence 1.1 | `static/fonts/` (served via `server.enableStaticServing`) |
| Tabler Icons (line icons, no emoji) | MIT | `assets/icons/` |
| Header world map | public domain (drawn from Natural Earth by `scripts/build_banner_art.py`) | `static/img/world.svg` |

## Demo patients (synthetic, `config/demo_cases.json`)

Dates are stored as "days before today" so the demos keep matching the live alert data.

| Demo | Shows |
|---|---|
| Fever and rash after Thailand and Bali | dengue missed in primary care (given ibuprofen); Zika alert in Indonesia, pregnancy question |
| Fever after visiting family in Lagos, stopover in Cairo | **incomplete on purpose**: Assess risk lists what is missing ("did they leave the airport in Cairo?", exposures). Once filled in: potential exposure to falciparum malaria (act today) with no prophylaxis; yellow fever lowered by vaccination |
| Showcase: nurse back from Goma and Leticia (Colombian Amazon), stopover in Addis Ababa | bat cave near Goma in a Marburg/Ebola area, fever 14 days after leaving, so "isolate now"; falciparum malaria and dengue (avoid NSAIDs) Tier 1; Oropouche fever from Leticia Tier 2; chloroquine resistance note for vivax from Colombia; GP record checks (low platelets, ibuprofen) with audit lines; airside transit in Addis Ababa; Ebola card when a North Kivu report is in the database |
| Cough four months after Spain | everything set aside by timing, "consider causes unrelated to travel" |
| Fever weeks after swimming in Lake Malawi | **incomplete on purpose** (Zanzibar departure date, vaccine check). Once filled in: potential exposure to schistosomiasis (Katayama); Ebola in Kenya excluded by timing |
| Pneumonia after Umrah | potential exposure to MERS from outbreak reports + camel contact |

## Files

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

