# Free-text reader (technical reference)

Back to the [README](../README.md). The code is in `src/travel_triage/freetext.py`; the word lists are in `config/free_text.toml`.

## What it does

The intake form has two free-text boxes: **Relevant medical history** and **Other symptoms**. Clinicians often write things there that the rules can use, such as "low platelets", "on prednisolone", "no travel vaccines" or "gum bleeding". After **Assess risk**, the app reads both boxes and lists what it found in a panel called **Found in the free text**, above the results:

- each finding is shown with what it means for the rules and the words as written, for example `Symptom: Bleeding ("gum bleeding")` or `Blood result: Platelets 85 x10^9/L (low) ("platelets 85")`;
- every finding starts ticked; **Add selected and reassess** adds the ticked ones to the form and runs the assessment again;
- a result written in words ("low platelets") is not offered when the GP record already has that test, so the recorded value is the one the rules use;
- **Keep as text only** leaves them out; they stay listed under "Kept as text only";
- phrases read as absent ("no rash", "stopped prednisolone") are listed too, under "Read as absent or stopped, not added", so the clinician can see how the text was read.

Nothing found in the free text changes a result until the clinician adds it.

## What it can read

| Kind | Examples | Where it goes |
|---|---|---|
| Symptoms | "rash", "aching muscles", "temperature 39.4", "bleeding gums" | the Symptoms field |
| Exposures | "swam in a lake", "mosquito bites", "dog bite", "funeral" | the Exposures field |
| Vaccines | "vaccinated against yellow fever", "Stamaril", "no vaccines" | the Vaccines field and "vaccines asked" |
| Malaria prophylaxis | "took Malarone", "no antimalarials" | the prophylaxis answer (and, for "yes", the record check) |
| Pregnancy | "12 weeks pregnant", "not pregnant" | the pregnancy answer (female patients) |
| Medicines | "prednisolone", "steroids", "ibuprofen", "methotrexate" | the medication and host rules, as if in the GP record |
| Blood results | "platelets 85", "Hb 9.2", "eosinophilia", "pancytopenia" | the laboratory rules, as if in the GP record |

Medicine names come from `config/host_rules.toml`, so a medicine added there is read in the free text too. A steroid written with "inhaler", "cream" or "eye drops" in the same sentence is read as not systemic, so it does not trigger the Strongyloides warning. Blood results written in other units are converted (haemoglobin in g/dL to g/L, counts per microlitre to 10^9/L). A result written only in words ("low platelets") has no value; the rule then shows it as "<150" and the audit line says no value was given. A result from the free text is taken as today's result.

## How negation works

The approach follows NegEx (Chapman et al., 2001), kept deliberately simple:

- a negation word ("no", "not", "denies", "without", "negative for", "stopped"...) reaches up to six words forward, within the same sentence;
- "but", "however", "now", "has", "reports" and similar words stop it: in "denies fever but has headache", fever is absent and headache is present;
- a word just after the phrase also negates it: "rash: none", "pregnancy test negative";
- if the same thing is written both ways ("no rash on Monday. Rash today"), the present reading wins.

Disease names that contain a symptom word are not read as symptoms: "had dengue fever in 2019" is not a fever now.

## Where an added finding shows

- **Case summary**: one line, "From the free text", lists every added item. The symptoms themselves look like any other symptom, so the card stays uncluttered.
- **Record and medication checks**: the audit trail has a **Notes** line, for example `"ibuprofen": added by the clinician from the free text, not in the GP record.` A phrase that gives several results ("pancytopenia") has one line.
- **Clinical note** (text and PDF): the same "From the free text" line under Patient.

The "no antimalarial prescription" rule needs a real GP record, so a medicine or result typed in the free text never makes it fire on its own.

## Why not a language model?

The brief asks for no patient data in public language models, and every alert must be explainable. A word list is less flexible than a model, but it runs on the device, gives the same answer every time, can be tested (`tests/test_freetext.py`), and every finding points at the exact words it came from. The clinician confirms each finding, which covers the cases the word list reads wrongly.

## Limits

- English only. The boxes accept any language, but only English words are recognised.
- Typing errors are not corrected ("plateletes" is not read).
- A negation word before a list negates the whole list: in "no vomiting, diarrhoea" both are absent (the usual meaning, but not always).
- Family history is not told apart: "her son had a fever" is read like the patient's own fever. The clinician confirms before anything is used.
- The word lists are provisional and need review by clinicians, like the rest of the rules.
