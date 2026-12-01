# Risk engine and follow-up prompts (technical reference)

Back to the [README](../README.md). The code is in `src/travel_triage/rules.py` and `followup.py`; every threshold is in `config/risk_rules.toml`.

## How a disease is classified

For every disease of `config/disease_reference.csv` and every place on the route, four questions, each answer shown as a reason:

1. **Link**: an outbreak report at that place whose period overlaps the stay (from 30 days before publication to 90-365 days after, depending on the source), or the country is endemic (`config/endemic_areas.toml`). A report more than 500 km from the city the patient visited counts as a weaker "same country, far away" link. UK FCDO travel advice is shown as context but never creates a link on its own ("Ebola screening at Ghana's airport" is not an outbreak in Ghana).
   - **Altitude** (`[altitude]` in `config/risk_rules.toml`): every town over 1,000 people in GeoNames carries its elevation. Above the limit for a disease (malaria 2,500 m; dengue, chikungunya and Zika 2,200 m; yellow fever 2,300 m) an endemic country is not counted as a link for that stop, and the card says so with the town's elevation. An outbreak report there still counts.
   - **City-level exceptions** (`config/local_areas.toml`): when the city of a stop was found, a list of about 40 places refines the country rule. "No transmission" places (for example Bogotá at about 2,600 m, or the malaria-free cities named by the CDC Yellow Book) remove the endemic link and say why; the disease is listed as not flagged with that reason, and an outbreak report there still counts. "Transmission" places in partly endemic countries (for example Buenaventura and the Colombian Pacific coast, or the Amazon around Iquitos and Manaus) count as a full endemic link, without the "only in parts of the country" cap. A stop recorded only as a country is unchanged.
2. **Timing**: exposure could have happened any day of the stay, so onset must be at least the minimum incubation after *arriving* and at most the maximum incubation + a margin (default 7 days, adjustable) after *leaving*. A missing departure date is taken from the arrival at the next place.
3. **Symptoms**: the symptoms ticked are compared with the table's `key_symptoms` text. Fever, chills, headache, muscle pain, fatigue and vomiting are *non-specific*.
4. **Modifiers**: matching exposures, effective vaccines (yellow fever, hepatitis A, MMR, polio lower a potential exposure to a possible match), airport-only transits and partly endemic countries cap at possible match.

The engine works with three internal levels; the app shows them as epidemiological categories, never as probabilities.

| Result (internal level) | When (simplified) |
|---|---|
| **Potential exposure identified** (HIGH) | outbreak near a visited place + a specific symptom, a matching exposure or a must-not-miss disease; *or* must-not-miss disease (falciparum malaria, viral haemorrhagic fevers, meningococcal disease, MERS...) in season with a specific symptom or exposure (malaria: fever alone); *or* strong symptoms + matching exposure; *or* 2+ specific symptoms; *or* animal bite in a rabies area. Diseases spread by close contact (Ebola, Lassa, MERS...) also need a matching exposure, as in the UK viral haemorrhagic fever risk assessment. |
| **Possible epidemiological match** (LOW) | a link and plausible timing, but weaker evidence. |
| **No matching alert found in the queried sources** (not flagged) | no link, timing impossible, no fitting symptom, or endemic-only with only non-specific symptoms. Still listed with the reason; it does not rule out infection. |
| **Insufficient information** | a link exists but the timing could not be checked (dates or onset missing). |

**Must not miss · act today** is a separate label, not a category: a must-not-miss disease (`must_not_miss` in `config/risk_rules.toml`) with a potential exposure. It says that guidance asks for same-day action; it is not a probability.

On each card the reasons are grouped into four blocks (`EVIDENCE_BLOCKS` in `rules.py`): outbreak report or endemic area; dates and incubation; symptoms; exposures, vaccines and transits.

All thresholds and vocabularies (symptoms, exposures, vaccines, must-not-miss list, alert windows) are in `config/risk_rules.toml`, so a clinician can review them without reading Python. Follow-up prompts (`followup.py`) are rules over the patient record: stopovers not asked, transit without "left the airport?", missing dates, gaps between places, onset missing, prophylaxis, vaccines and exposures relevant to the route, pregnancy when it changes management, and older travel (*P. vivax* up to 3 years).


## Rules added for the hackathon brief scenarios

The brief's four scenarios and its negative control are in `config/brief_scenarios.json`, each with what the brief expects to see; `tests/test_brief_scenarios.py` runs the engine on them on every change.

* **Viral haemorrhagic fever screen** (`[hcid_screen]` in `config/risk_rules.toml`, `hcid_screen()` in `rules.py`): fever within 21 days of leaving a place where Lassa, Ebola, Marburg or Crimean-Congo haemorrhagic fever is endemic or reported puts an urgent three-question screen first in *Ask the patient* and in the *act today* box (rural stay or rodents; unexplained bleeding; healthcare contact, sick people or funerals), as in the UKHSA (ACDP) VHF risk assessment. It does not depend on the disease card: the Lassa card can be set aside (only non-specific symptoms, outside the December-April peak) while the screen is still shown. Outside the peak season only the wording changes.
* **Fixed safety notes** (`[safety]`): whenever dengue, chikungunya or Zika is flagged, the card says to avoid NSAIDs and aspirin until dengue is excluded, and to rule out malaria when the route also has a malaria link.
* **Multi-country summaries** (`multi_country_min` in `[alerts]`): a report that names 4 or more countries (e.g. ECDC "Ebola disease: Multi-country outbreak", which names France for one imported case) no longer creates an outbreak in a country that was only found in its text. That country is listed as "only named in a multi-country summary". Regions and cities named in the text, countries in the title and countries stated by the source still count.
* **Strongyloidiasis** is in the disease table (`strongy`): incubation from 14 days with no practical upper limit (the infection persists for life, WHO), endemic in tropical and subtropical regions, with exposures *rural stay* and *walking barefoot / skin contact with soil*. The steroid trigger of scenario 4 needs the GP record (medications, eosinophils) and is the next step; its test is marked as expected to fail until then.

## GP record and host, medication and laboratory rules

Each brief scenario links a synthetic GP record: an HL7 FHIR R4 `Bundle` in `data/fhir/` (written by `scripts/build_fhir_records.py`) with the resources a GP Connect / Summary Care Record query returns: `Patient`, `Condition`, `MedicationStatement`, `Immunization` and `Observation` (full blood count with LOINC codes, and travel or residence abroad recorded by the GP). Dates are stored relative to an anchor date and shifted to today on loading. `src/travel_triage/fhir.py` reads them; the app shows the record next to the form.

`src/travel_triage/host_rules.py` then applies deterministic rules, with medicine lists and thresholds in `config/host_rules.toml`:

| Rule | Fires when | Priority |
|---|---|---|
| `strongy_immunosuppression` | systemic corticosteroid or biologic/immunosuppressant + any past stay in a *Strongyloides* area (triage route or GP record), with no time limit | act today; makes strongyloidiasis "act today" |
| `no_antimalarial` | fever + falciparum rated a potential exposure + no antimalarial prescription covering the stay | act today |
| `nsaid_dengue` | an NSAID or aspirin is recorded while dengue, chikungunya or Zika is flagged | act today |
| `thrombocytopenia_travel` | platelets below 150 x10^9/L in the last 14 days + a flagged travel infection that lowers platelets | act today |
| `eosinophilia_tropical` | eosinophils above 0.5 x10^9/L at any time + a stay in a *Strongyloides* or schistosomiasis area | consider |
| `pancytopenia_vl` | low haemoglobin, white cells and platelets in the last 60 days + a stay in a leishmaniasis area within its maximum incubation | consider |

Every alert shows its audit trail: the exact record field (resource id, value, date), the time from leaving each place to symptom onset, and the rule with its source. An "act today" alert marks the disease it names as act today only when the engine already rates it a potential exposure; it never raises a category by itself. Medicines are matched by name (and route, so an inhaled steroid does not count); in production a dm+d / SNOMED CT code match would replace this.

## Tiers on the Travel Triage Card

Results are grouped in three tiers, so the most urgent actions are read first and low-value matches stay out of the way. The tier is derived from the category and the safety rules above; the category stays on each card as a label, and nothing here is a probability.

| Tier | What goes in it | Shown |
|---|---|---|
| 1 · Immediate action, isolation or urgent test | `act_today` (a must-not-miss disease with a potential exposure, or a disease escalated by an "immediate" GP record rule); a potential exposure with a medication-safety note (e.g. avoid NSAIDs in dengue); "immediate" record and medication checks | open, first |
| 2 · Consider in the differential | other potential exposures (travel, timing and symptoms fit, including months or years after travel); "consider" record checks | open |
| 3 · Routine / low likelihood | possible epidemiological matches only (e.g. partly endemic country, non-specific symptoms) | collapsed |

Diseases set aside ("no match found") have no tier and stay in their own collapsed list with the reason. The clinical note prefixes each disease and record check with its tier. `DiseaseAssessment.tier` and `HostAlert.tier` hold the rule; `tests/test_brief_scenarios.py` checks that each brief scenario lands in the expected tier and that the control has nothing in Tier 1 or 2.

## Two-pane page and the incubation timeline

The patient assessment page has two panes. Before an assessment, the intake form is on the left and the guidance on the right. After "Assess risk", the left pane (about 40%) shows the case as assessed (every answer from the form: patient, symptoms, route, medical history, other symptoms, vaccinations, prophylaxis, exposures) with an "Edit the case details" button, and under it the linked GP record (medications, blood results, conditions, travel abroad, immunisations). The form stays on the page out of view, so no answer is lost. The right pane (about 60%) is the Travel Triage Card, in reading order: tier counts, the "Tier 1 · act today" box, the travel and incubation timeline, the questions to ask the patient, every result card by tier (all open), and the diseases set aside with the reason. The map and the clinical note follow at full width. No clinical text is smaller than about 15 px.

The timeline (`src/travel_triage/timeline.py`) has one row per flagged disease, Tier 1 first. Each row shows:

- the incubation period from the reference table (grey bar), plus the timing margin the rules add (dashed);
- the patient's possible incubation for the stay that gave the result (navy line): from leaving the place to symptom onset (shortest) to arriving there (longest);
- a line at 21 days, the usual front-door travel question.

The axis is logarithmic from 1 day to 50 years, so a 5-day dengue exposure and a 4-year *Strongyloides* exposure fit on one chart. The text under each name gives the same numbers and the timing result. The chart only draws what `rules.check_timing` already used; it adds no rule. Colours show the kind of data (reference vs patient), never a level of risk.

## Reading a report: publisher, level, status and place

Each outbreak report shows the following separately, so that none of them is mistaken for the patient's risk:

* **Publisher** (`source_authority`): official public-health agency (WHO, CDC, ECDC), government travel advice (UK FCDO), secondary source or news. Map colours mean this, not risk.
* **Source's own level** (`alert_level`): e.g. CDC travel notice Level 1–4, with the source's explanation of its scale. It is travel advice, not a probability of infection. The app's categories are prompts, not probabilities either.
* **Kind**: FCDO items are `travel_advice`. They appear under *Travel advice (context)* and never count as an outbreak at a visited place.
* **Status and dates**: active / closed / historical / not stated, the publication date, and *used as evidence until*. That date is the source's end date when it gives one; otherwise it is this app's rule (publication + 90–365 days, depending on the source).
* **Location basis**: country stated by the source, or country / region / city found automatically in the text, which can be wrong. A region is drawn as a dashed ring around its approximate centre, an area rather than the place of cases.

The collector wakes up about every hour and refreshes each source when its interval has passed (2 to 6 hours). Runs can still be delayed, so the app shows the real time of each source's last successful check.

