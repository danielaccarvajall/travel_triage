# Multilingual support

The language selector offers English, Spanish, French, German, Italian, Polish, Simplified Chinese, Arabic and Hindi. Country labels come from Babel’s CLDR data. Travel rows, symptom choices, exposure choices and vaccine choices retain their stable codes internally when the language changes.

## Clinical review

Treat the seven new locales and the translated disease reference text as **draft translations**. The assessment and its exported note flag draft clinical content. The English reference remains the source for clinical verification. Compare the translations with English before clinical use, particularly:

- `safety.*`, `followup.hcid_*`, `tag.act_today`, `host.*` and `reason.*`.
- Disease reference fields for red flags, diagnostic tests, follow-up questions, incubation and transmission.
- Resistance notes (`amr.*` in `locales/clinical/`, from `config/amr_reference.toml`): drug names, resistance terms and the action to take.
- Symptom, vaccine and exposure labels, since these guide entry of structured clinical inputs.
- Negation, thresholds, time windows, timing of tests or isolation, drug names and source citations.

The new locale files include draft translations generated offline and targeted hand edits. A native-speaking clinician should sign off on each clinical locale. Interface text lives in `src/travel_triage/locales/`. Display-only disease reference translations live in `src/travel_triage/locales/clinical/` and fall back to the English CSV field. Change the structured clinical reference and risk configuration through their existing review process.

## Offline names and exports

- Country selectors show localized labels and keep ISO 3166-1 alpha-2 codes. The resolver also accepts codes, English/GeoNames labels and exact names from the active locale.
- City and first-level region matching uses the public GeoNames alternate-name index in `data/place_names.json.gz` (GeoNames, CC BY 4.0). It is linked to the existing local gazetteer by snapshot checksum. To rebuild it, download the public `cities1000.zip`, `admin1CodesASCII.txt` and `alternateNamesV2.zip` files to a local directory and run `python scripts/build_place_names.py DIR`. Rebuild the sidecar when replacing `data/places.csv.gz`. Source data and attribution are available from [GeoNames](https://www.geonames.org/export/).
- Place lookups and disease alias searches run locally. They do not call a geocoder, translation service or language model at runtime. Name matches keep the original coordinates and elevation. Country-only fallbacks and the app’s place-match confirmation still apply.
- Arabic uses right-to-left text layout in the app and the report. The PDF uses embedded Noto fonts from Google Fonts, bundled with their SIL Open Font Licenses, and HarfBuzz shaping through fpdf2. Text exports use UTF-8. PDFs and text are generated in memory in the existing session.
- The worldwide reports filter accepts disease names and common aliases in the active language. The matcher also accepts an explicit language in its Python API. Existing surveillance connectors keep their English matching defaults.
- The **Outbreak Intelligence** panel on Overview localises filters, totals, pathogen labels, dates, evidence roles, geographic attribution and uncertainty notices. It retains the same candidate grouping and filters across languages. Publisher names, original report titles and source links remain as published. Review the translated evidence and uncertainty wording before clinical-facing use.

## Coverage and limitations

GeoNames coverage varies by country, granularity and script. The index includes aliases linked to the shipped city and first-level region snapshot. Historical names are omitted. Ambiguous names are resolved using the supplied country, any matching region qualifier and the existing city/population ordering. Chinese, Arabic and Indic place names use normalized exact matching, while Latin place names also retain the existing typo fallback.

Disease matching uses a finite alias dictionary and word boundaries, with substring matching for unsegmented Chinese. Free-text negation handling in the surveillance collector is English-focused. Structured symptoms and exposures use localized options. Free-text notes, incoming report titles, source citations, record text and third-party basemap labels remain in their original language. The existing third-party basemap tile server can see the viewed area. Browser glyph availability depends on the device’s fonts. The bundled PDF fonts cover the supported scripts and common Latin characters; characters outside their coverage use a replacement glyph in the PDF. The UTF-8 text download preserves those characters and the logical reading order.

Run `python -m pytest` with the app and development extras installed. Tests cover locale keys and formatting, input recognition, language-independent risk outcomes and Unicode exports.
