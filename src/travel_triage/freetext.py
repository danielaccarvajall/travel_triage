"""Read the two free-text boxes for things the rules can use.

The clinician may write "low platelets", "on prednisolone" or "no vaccines" in
"Relevant medical history" or "Other symptoms" instead of (or as well as)
ticking the matching box. This module finds those phrases, so the app can
offer to add them to the structured answers.

Design choices, in order of importance:

1. **Local and deterministic.** A list of words and phrases
   (``config/free_text.toml``), matched with regular expressions. No language
   model and no outside service: patient text never leaves the app, and the
   same text always gives the same result, which can be tested.
2. **Negation.** "No rash", "denies fever", "not pregnant", "stopped
   prednisolone" are read as ABSENT, using a short list of negation words
   that reach a few words forward within the same clause (the approach of
   the NegEx algorithm, Chapman et al., 2001, kept deliberately simple).
3. **Suggest, never decide.** :func:`extract` only returns findings. Nothing
   changes a result until the clinician adds it (:func:`apply`), and every
   added item is listed under "From the free text" in the case summary and the note.

Known limits (also in docs/free-text.md): English only; a negation word
before a list negates the whole list up to a "but"; typing errors are not
corrected; family history ("mother had malaria") is not told apart.
"""

from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass, replace
from datetime import date
from functools import cache
from pathlib import Path

from .fhir import GpRecord, Lab, Medication
from .patient import Patient

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "free_text.toml"
FREE_TEXT_RECORD_ID = "free-text"
SOURCE = "free text"  # Medication.source of an item added from the free text

# Kinds that the form already has a field for, and those that only the record rules read.
FORM_KINDS = ("symptom", "exposure", "vaccine", "no_vaccines", "prophylaxis", "pregnancy")
RECORD_KINDS = ("medication", "lab")
PANCYTOPENIA = ("haemoglobin", "wbc", "platelets")

# Disease names that contain a symptom word: "had dengue fever in 2019" is not a fever now.
_NOT_SYMPTOMS = [
    r"(?:dengue|typhoid|paratyphoid|yellow|scarlet|lassa|rift valley|q|hay|glandular|rheumatic|spotted"
    r"|relapsing|enteric|ha?emorrhagic|marburg|west nile|rat-?bite|trench|undulant|sand ?fly|typhus)"
    r" fevers?",
    r"tick-?borne(?: encephalitis)?",
    r"japanese encephalitis",
]


@dataclass(frozen=True)
class Finding:
    """One thing read in the free text.

    ``kind`` is symptom, exposure, vaccine, no_vaccines, prophylaxis, pregnancy,
    medication or lab. ``value`` is the id it maps to (a symptom id, a
    medication class, a lab id) or "yes"/"no" for prophylaxis and pregnancy.
    ``phrase`` is the words as written, shown to the clinician.
    """

    kind: str
    value: str
    phrase: str
    negated: bool = False
    name: str = ""  # medication: the medicine as written ("prednisolone")
    route: str = ""  # medication: "", "inhaled" or "topical"
    number: float | None = None  # lab: the value, in the unit of host_rules.toml
    flag: str = ""  # lab: "L", "H" or "" (normal)

    @property
    def key(self) -> str:
        """Stable id, used to remember which findings the clinician added."""
        if self.kind == "medication":
            return f"medication:{self.value}:{self.name}:{self.route}"
        if self.kind == "lab":
            return f"lab:{self.value}:{self.number if self.number is not None else self.flag}"
        return f"{self.kind}:{self.value}"


# --------------------------------------------------------------------------- vocabulary


@cache
def load_vocabulary(path: Path = CONFIG_FILE) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def _rx(patterns) -> re.Pattern:
    """Whole-word, case-insensitive alternation of the patterns, plural allowed."""
    body = "|".join(f"(?:{p})" for p in sorted(patterns, key=len, reverse=True))
    return re.compile(rf"(?<![\w-])(?:{body})(?:s|es)?(?![\w-])")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text)


def _has_phrase(words: list[str], phrases) -> bool:
    joined = " " + " ".join(words) + " "
    return any(f" {p} " in joined for p in phrases)


@dataclass
class _Compiled:
    terms: list[tuple[str, str, re.Pattern]]  # (kind, value, pattern)
    not_symptoms: re.Pattern
    vaccine_cue: re.Pattern
    vaccine_none: re.Pattern
    vaccine_names: dict[str, re.Pattern]
    vaccine_brands: re.Pattern
    routes: dict[str, re.Pattern]
    lab_names: dict[str, re.Pattern]
    lab_words: list[tuple[str, str, re.Pattern]]  # (lab id, "L"/"H", pattern)
    neg_before: list[str]
    neg_after: re.Pattern
    breaks: list[str]
    window: int
    low: list[str]
    high: list[str]


@cache
def _compiled(host_names: tuple[tuple[str, tuple[str, ...]], ...], path: Path = CONFIG_FILE) -> _Compiled:
    v = load_vocabulary(path)
    terms: list[tuple[str, str, re.Pattern]] = []
    for kind, section in (("symptom", "symptoms"), ("exposure", "exposures")):
        for value, pats in v[section].items():
            terms.append((kind, value, _rx(pats)))
    terms.append(("prophylaxis", "yes", _rx(v["prophylaxis"]["terms"])))
    terms.append(("pregnancy", "yes", _rx(v["pregnancy"]["terms"])))
    meds = {cls: list(pats) for cls, pats in v["medications"].items() if cls != "local_routes"}
    for cls, names in host_names:
        if cls != "antimalarial":  # read as malaria prophylaxis instead
            meds.setdefault(cls, []).extend(re.escape(n) for n in names)
    for cls, pats in meds.items():
        terms.append(("medication", cls, _rx(pats)))
    vac = v["vaccines"]
    neg = v["negation"]
    lab_words = []
    for lab_id, spec in v["labs"].items():
        for flag, key in (("L", "low"), ("H", "high")):
            if spec.get(key):
                lab_words.append((lab_id, flag, _rx(spec[key])))
    return _Compiled(
        terms=terms,
        not_symptoms=_rx(_NOT_SYMPTOMS),
        vaccine_cue=_rx(vac["cue"]),
        vaccine_none=_rx(vac["none"]),
        vaccine_names={
            k: _rx(p) for k, p in vac.items() if k not in ("cue", "none", "brands") and isinstance(p, list)
        },
        vaccine_brands=_rx(vac["brands"]),
        routes={k: _rx(p) for k, p in v["medications"]["local_routes"].items()},
        lab_names={k: _rx(s["name"]) for k, s in v["labs"].items() if s.get("name")},
        lab_words=lab_words,
        neg_before=list(neg["before"]),
        neg_after=re.compile(
            r"^\s*(?:[:=-]\s*)?(?:" + "|".join(re.escape(w) for w in neg["after"]) + r")(?![\w])"
        ),
        breaks=list(neg["breaks"]),
        window=int(neg.get("window", 6)),
        low=list(v["qualifiers"]["low"]),
        high=list(v["qualifiers"]["high"]),
    )


def _host_names(host_cfg: dict | None) -> tuple[tuple[str, tuple[str, ...]], ...]:
    classes = (host_cfg or {}).get("medication_classes", {})
    return tuple((cls, tuple(spec.get("names", []))) for cls, spec in classes.items())


# --------------------------------------------------------------------------- reading


def normalise(text: str) -> str:
    text = (text or "").lower().replace("’", "'").replace("‘", "'")
    return re.sub(r"[ \t]+", " ", text)


def clauses(text: str) -> list[str]:
    """Sentences and lines; a decimal point ("39.4") does not end a clause."""
    parts = re.split(r"(?<!\d)[.;!?\n]|[.;!?\n](?!\d)", normalise(text))
    return [p for p in parts if p.strip()]


def _negated_before(c: _Compiled, before: str) -> bool:
    words = _words(before)
    # A break word ("but", "has") ends the reach of an earlier negation, unless it is part of
    # the negation itself ("has not had any bleeding").
    for i in range(len(words) - 1, -1, -1):
        if words[i] not in c.breaks and " ".join(words[i : i + 2]) not in c.breaks:
            continue
        prev = words[i - 1] if i else ""
        if (
            prev in ("not", "never")
            or prev.endswith("n't")
            or _has_phrase(words[i + 1 : i + 3], c.neg_before)
        ):
            continue
        words = words[i + 1 :]
        break
    return _has_phrase(words[-c.window :], c.neg_before)


def _is_negated(c: _Compiled, clause: str, start: int, end: int) -> bool:
    return _negated_before(c, clause[:start]) or bool(c.neg_after.match(clause[end:]))


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _lab_value(lab_id: str, value: float) -> float:
    """Bring a typed value to the unit of host_rules.toml (10^9/L, g/L)."""
    if lab_id == "haemoglobin" and value < 25:  # g/dL -> g/L
        return round(value * 10, 1)
    if lab_id == "platelets" and value >= 2000:  # per microlitre -> 10^9/L
        return round(value / 1000, 1)
    if lab_id in ("wbc", "eosinophils") and value >= 100:  # per microlitre -> 10^9/L
        return round(value / 1000, 2)
    return value


def _lab_flag(lab_id: str, value: float, host_cfg: dict | None, sex: str) -> str:
    spec = ((host_cfg or {}).get("labs") or {}).get(lab_id, {})
    low = spec.get("low_male") if sex == "male" and "low_male" in spec else spec.get("low")
    if low is not None and value < low:
        return "L"
    if spec.get("high") is not None and value > spec["high"]:
        return "H"
    return ""


def extract(text: str, host_cfg: dict | None = None, sex: str = "unknown") -> list[Finding]:
    """Everything the vocabulary recognises in ``text``, present or negated.

    One finding per key: if a thing is written both ways ("no rash at first,
    rash today"), the present reading wins.
    """
    c = _compiled(_host_names(host_cfg))
    found: dict[str, Finding] = {}

    def add(f: Finding) -> None:
        old = found.get(f.key)
        if old is None or (old.negated and not f.negated):
            found[f.key] = f

    for clause in clauses(text):
        taken: list[tuple[int, int]] = [(m.start(), m.end()) for m in c.not_symptoms.finditer(clause)]

        def free(s: int, e: int, spans=taken) -> bool:
            return not any(a <= s and e <= b and (a, b) != (s, e) for a, b in spans)

        # Vaccines first: their names ("yellow fever") must not be read as symptoms.
        cue = c.vaccine_cue.search(clause)
        named = False
        for vid, rx in c.vaccine_names.items():
            for m in rx.finditer(clause):
                brand = c.vaccine_brands.fullmatch(m.group())
                if not (cue or brand):
                    continue
                named = True
                taken.append((m.start(), m.end()))
                start = min(m.start(), cue.start()) if cue else m.start()
                neg = _is_negated(c, clause, start, m.end()) or (
                    cue is not None and _is_negated(c, clause, cue.start(), cue.end())
                )
                add(Finding("vaccine", vid, m.group(), neg))
        none = c.vaccine_none.search(clause)
        if none and not named:
            add(Finding("no_vaccines", "none", none.group()))
        elif cue and not named and _is_negated(c, clause, cue.start(), cue.end()):
            # "No vaccines", "has not had any travel jabs": asked, none given.
            add(Finding("no_vaccines", "none", clause[max(0, cue.start() - 20) : cue.end()].strip()))

        # Laboratory results: "platelets 85", "Hb 9.2", "low platelets", "eosinophilia".
        for lab_id, rx in c.lab_names.items():
            for m in rx.finditer(clause):
                taken.append((m.start(), m.end()))
                after = clause[m.end() :]
                num = re.match(
                    r"\s*(?:count\s*)?(?:(?:of|is|was|were|at|now|today)\s+|[:=]\s*|-\s*)?(\d+(?:[.,]\d+)?)",
                    after,
                )
                if num and _number(num.group(1)) is not None:
                    value = _lab_value(lab_id, _number(num.group(1)))
                    phrase = (m.group() + after[: num.end()]).strip()
                    add(
                        Finding(
                            "lab", lab_id, phrase, number=value, flag=_lab_flag(lab_id, value, host_cfg, sex)
                        )
                    )
                    continue
                before_words = _words(clause[: m.start()])[-2:]
                after_m = re.match(
                    r"\s*(?:count\s*)?(?:(?:are|is|was|were)\s+)?(not\s+)?(?:very\s+)?([a-z]+)", after
                )
                for flag, quals in (("L", c.low), ("H", c.high)):
                    if any(w in quals for w in before_words):
                        neg = _is_negated(c, clause, m.start() - len(" ".join(before_words)) - 1, m.end())
                        add(Finding("lab", lab_id, " ".join([*before_words, m.group()]), neg, flag=flag))
                    elif after_m and after_m.group(2) in quals:
                        neg = bool(after_m.group(1)) or _is_negated(c, clause, m.start(), m.end())
                        add(
                            Finding(
                                "lab", lab_id, (m.group() + after[: after_m.end()]).strip(), neg, flag=flag
                            )
                        )
        for lab_id, flag, rx in c.lab_words:
            for m in rx.finditer(clause):
                taken.append((m.start(), m.end()))
                neg = _is_negated(c, clause, m.start(), m.end())
                ids = (lab_id,)
                # "eosinophilia 0.8": keep the number when one follows.
                num = re.match(r"\s*(?:of\s+|[:=(]\s*)?(\d+(?:[.,]\d+)?)", clause[m.end() :])
                if len(ids) == 1 and num and not neg and _number(num.group(1)) is not None:
                    value = _lab_value(lab_id, _number(num.group(1)))
                    phrase = clause[m.start() : m.end() + num.end()].strip()
                    add(
                        Finding(
                            "lab", lab_id, phrase, number=value, flag=_lab_flag(lab_id, value, host_cfg, sex)
                        )
                    )
                    continue
                add(Finding("lab", lab_id, m.group(), neg, flag=flag))

        # Symptoms, exposures, medicines, prophylaxis, pregnancy. A longer match wins over a
        # shorter one inside it ("vesicular rash" is not also "rash").
        matches = [
            (kind, value, m) for kind, value, rx in c.terms for m in rx.finditer(clause) if m.group().strip()
        ]
        spans = taken + [(m.start(), m.end()) for _, _, m in matches]
        for kind, value, m in matches:
            if not free(m.start(), m.end(), spans):
                continue
            if any(a <= m.start() and m.end() <= b for a, b in taken):
                continue
            neg = _is_negated(c, clause, m.start(), m.end())
            if kind == "prophylaxis":
                add(Finding("prophylaxis", "no" if neg else "yes", m.group()))
            elif kind == "pregnancy":
                add(Finding("pregnancy", "no" if neg else "yes", m.group()))
            elif kind == "medication":
                route = next((r for r, rx in c.routes.items() if rx.search(clause)), "")
                add(Finding("medication", value, m.group(), neg, name=m.group(), route=route))
            else:
                add(Finding(kind, value, m.group(), neg))
    # "Low platelets on Monday, platelets 85 today": the number is the more useful reading.
    numbered = {f.value for f in found.values() if f.kind == "lab" and f.number is not None}
    for key, f in list(found.items()):
        if f.kind == "lab" and f.number is None and f.value in numbered:
            del found[key]
    # The two readings of prophylaxis or pregnancy can both appear; the present one wins.
    for kind in ("prophylaxis", "pregnancy"):
        if f"{kind}:yes" in found and f"{kind}:no" in found:
            del found[f"{kind}:no"]
    return list(found.values())


def extract_patient(patient: Patient, host_cfg: dict | None = None) -> list[Finding]:
    """Findings in both free-text boxes of this patient."""
    text = "\n".join(x for x in (patient.medical_history, patient.other_symptoms) if x)
    return extract(text, host_cfg, patient.sex)


# --------------------------------------------------------------------------- using them


@cache
def _lab_codes() -> dict[str, set[str]]:
    """LOINC codes of each lab id (config/host_rules.toml)."""
    with open(CONFIG_FILE.parent / "host_rules.toml", "rb") as fh:
        labs = tomllib.load(fh).get("labs", {})
    return {k: set(v.get("loinc", [])) for k, v in labs.items()}


def in_record(patient: Patient, lab_id: str) -> bool:
    """Does the GP record already hold a result for this test?"""
    if patient.record is None:
        return False
    ids = PANCYTOPENIA if lab_id == "pancytopenia" else (lab_id,)
    codes = _lab_codes()
    return all(any(lab.loinc in codes.get(i, ()) for lab in patient.record.labs) for i in ids)


def reflected(patient: Patient, f: Finding) -> bool:
    """Does the structured form or the GP record already say this (so there is nothing to add)?"""
    if f.kind == "lab" and f.number is None and in_record(patient, f.value):
        # "Low platelets" adds nothing to a record that has the platelet count, and taken as
        # today's result it would hide the recorded value from the rules.
        return True
    if f.kind == "symptom":
        return f.value in patient.symptoms
    if f.kind == "exposure":
        return f.value in patient.exposures
    if f.kind == "vaccine":
        return f.value in patient.vaccines
    if f.kind == "no_vaccines":
        return patient.vaccines_asked
    if f.kind == "prophylaxis":
        return patient.malaria_prophylaxis == f.value
    if f.kind == "pregnancy":
        return patient.pregnant is (f.value == "yes") or patient.sex == "male"
    if f.kind == "medication" and patient.record is not None:
        # Already in the GP record under that name: the record rules read it from there.
        if any(f.name.lower() in m.text.lower() for m in patient.record.medications):
            return True
    return any(x.key == f.key for x in patient.free_text)


def suggestions(patient: Patient, findings: list[Finding], dismissed=()) -> list[Finding]:
    """Present findings that would add something, and that the clinician has not set aside."""
    return [f for f in findings if not f.negated and f.key not in dismissed and not reflected(patient, f)]


def apply(patient: Patient, chosen: list[Finding]) -> Patient:
    """The patient with the chosen findings added to the structured answers.

    Each added finding is also kept in ``patient.free_text`` so that it can be
    listed in the case summary and the note, and named in the audit trail.
    """
    p = replace(
        patient,
        symptoms=list(patient.symptoms),
        exposures=list(patient.exposures),
        vaccines=list(patient.vaccines),
        free_text=list(patient.free_text),
    )
    for f in chosen:
        if f.negated:
            continue
        if f.kind == "symptom" and f.value not in p.symptoms:
            p.symptoms.append(f.value)
        elif f.kind == "exposure" and f.value not in p.exposures:
            p.exposures.append(f.value)
        elif f.kind == "vaccine":
            if f.value not in p.vaccines:
                p.vaccines.append(f.value)
            p.vaccines_asked = True
        elif f.kind == "no_vaccines":
            p.vaccines_asked = True
        elif f.kind == "prophylaxis":
            p.malaria_prophylaxis = f.value
        elif f.kind == "pregnancy" and p.sex != "male":
            p.pregnant = f.value == "yes"
        if all(x.key != f.key for x in p.free_text):
            p.free_text.append(f)
    return p


def from_text(patient: Patient, kind: str) -> set[str]:
    """Values of this kind that were added from the free text."""
    return {f.value for f in patient.free_text if f.kind == kind}


def record_with_free_text(record: GpRecord | None, patient: Patient, host_cfg: dict) -> GpRecord | None:
    """The GP record plus the medicines and results added from the free text.

    Without a GP record, a record holding only those items is returned, so the
    medication and laboratory rules can still read them. Its id is
    ``FREE_TEXT_RECORD_ID``, so a rule that needs a real record (such as "no
    antimalarial prescribed") can tell the difference.
    """
    meds, labs = [], []
    seen_on: date = patient.seen_on
    for i, f in enumerate(x for x in patient.free_text if x.kind in RECORD_KINDS or x.kind == "prophylaxis"):
        if f.kind == "medication":
            meds.append(
                Medication(
                    f"free-text-{i + 1}",
                    f.name[:1].upper() + f.name[1:],  # shown at the start of the alert sentence
                    "",
                    f.route,
                    None,
                    None,
                    "active",
                    SOURCE,
                    classes=(f.value,),
                    phrase=f.phrase,
                )
            )
        elif f.kind == "prophylaxis" and f.value == "yes":
            meds.append(
                Medication(
                    f"free-text-{i + 1}",
                    f.phrase,
                    "",
                    "",
                    None,
                    None,
                    "active",
                    SOURCE,
                    classes=("antimalarial",),
                    phrase=f.phrase,
                )
            )
        elif f.kind == "lab":
            # "Pancytopenia" is one finding for the clinician and three low results for the rules.
            for lab_id in PANCYTOPENIA if f.value == "pancytopenia" else (f.value,):
                spec = host_cfg.get("labs", {}).get(lab_id)
                if not spec:
                    continue
                labs.append(
                    Lab(
                        f"free-text-{i + 1}-{lab_id}",
                        spec["loinc"][0],
                        lab_id,  # the lab id: the audit line names it in the clinician's language
                        f.number if f.number is not None else math.nan,
                        spec.get("unit", ""),
                        seen_on,
                        qualitative="" if f.number is not None else f.flag,
                        source=SOURCE,
                        phrase=f.phrase,
                    )
                )
    if not meds and not labs:
        return record
    base = record or GpRecord(FREE_TEXT_RECORD_ID, sex=patient.sex)
    return replace(base, medications=base.medications + meds, labs=base.labs + labs)
