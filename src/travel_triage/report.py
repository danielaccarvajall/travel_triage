"""The clinical note: a clean summary to paste into, or attach to, the patient record.

Built from the assessment the clinician just ran. It exists only in the
browser session: the app offers it as copyable text and as a PDF generated
in memory, and never saves it.

The note is a list of sections (title + lines). ``to_text`` and ``to_pdf``
render the same content, so the two downloads always agree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from .patient import Patient, StopKind
from .rules import AUTHORITY_RANK, Assessment, DiseaseAssessment, Level
from .sciname import _NAME as _SCI

MAX_SOURCES = 3  # reports listed per disease in the note


@dataclass
class Section:
    title: str
    lines: list[str] = field(default_factory=list)


@dataclass
class ClinicalNote:
    title: str
    generated: str
    sections: list[Section]
    footer: str


def _best_reasons(d: DiseaseAssessment, t) -> list[str]:
    """Reasons for the stop that gave the disease its level, then the modifiers."""
    shown = [f for f in d.findings if f.level == d.level] or d.findings
    reasons = shown[0].reasons + d.modifiers if shown else d.modifiers
    seen, out = set(), []
    for r in reasons:
        text = t.reason(r)
        if text not in seen:
            seen.add(text)
            out.append(text)
    return out


def audit_text(line, t) -> str:
    """One audit line (record field, travel, rule), translated."""
    params = dict(line.params)
    if line.kind == "travel":
        params["src"] = t("host.from." + params.get("source", "triage"))
        if "unit" in params:
            params["unit_label"] = t("host.unit." + params["unit"])
    if line.kind == "record" and "unit" in params:
        params["unit"] = params["unit"].replace("10*9", "10^9")
    if "flag" in params:
        params["flag"] = t("gp.flag." + params["flag"])
    return t("host.audit." + line.code, **params)


def _sources(d: DiseaseAssessment, t) -> list[str]:
    seen, out = set(), []
    items = [e for e in d.evidence if e.counts_as_case_report]
    for e in sorted(
        items,
        key=lambda e: (
            AUTHORITY_RANK.get(e.alert.source_authority, 9),
            -(e.alert.published or date.min).toordinal(),
        ),
    ):
        a = e.alert
        if a.alert_id in seen:
            continue
        seen.add(a.alert_id)
        out.append(
            t(
                "note.source_line",
                source=a.source_label,
                authority=a.source_authority,
                published=a.published or "?",
                status=t(f"status.{a.status}"),
                place=e.place.label,
                url=a.url,
            )
        )
        if len(out) == MAX_SOURCES:
            break
    return out


def build_note(
    p: Patient,
    a: Assessment,
    fus,
    t,
    ref,
    country_name=lambda c: c,
    data_checked: str = "",
    now: datetime | None = None,
) -> ClinicalNote:
    now = now or datetime.now(UTC)
    sections: list[Section] = []
    vocab = {"symptom": ref.symptoms, "vaccine": ref.vaccines, "exposure": ref.exposures}

    def label(kind: str, value: str) -> str:
        opt = vocab[kind].get(value)
        return t.label(kind, value, opt.label if opt else value)

    sex = t(f"sex.{p.sex}") if p.sex else "?"
    patient = Section(
        t("note.patient"),
        [
            t("note.age_sex", age=p.age if p.age is not None else "?", sex=sex),
            f"{t('patient.onset')}: {p.onset or '?'}",
            f"{t('patient.symptoms')}: {', '.join(label('symptom', s) for s in p.symptoms) or '-'}",
        ],
    )
    if p.other_symptoms:
        patient.lines.append(f"{t('note.other_symptoms')}: {p.other_symptoms}")
    if p.medical_history:
        patient.lines.append(f"{t('patient.history')}: {p.medical_history}")
    if p.pregnant is not None:
        patient.lines.append(f"{t('patient.pregnant')} {t('yesno.yes') if p.pregnant else t('yesno.no')}")
    sections.append(patient)

    route = Section(t("export.route"))
    for i, s in enumerate(p.route, 1):
        kind = t("route.transit") if s.kind == StopKind.TRANSIT else t("route.stay")
        place = f"{s.place}, {country_name(s.country_code)}" if s.place else country_name(s.country_code)
        extra = ""
        if s.kind == StopKind.TRANSIT and s.left_airport is not None:
            extra = f"; {t('note.left_airport')}: {t('yesno.yes') if s.left_airport else t('yesno.no')}"
        route.lines.append(f"{i}. {place} ({kind}) {s.arrived or '?'} to {s.left or '?'}{extra}")
    sections.append(route)

    sections.append(
        Section(
            t("note.prevention"),
            [
                f"{t('note.vaccines')}: {', '.join(label('vaccine', v) for v in p.vaccines) or t('note.none_recorded')}",
                f"{t('history.prophylaxis')}: {t('prophylaxis.' + p.malaria_prophylaxis)}",
                f"{t('note.exposures')}: {', '.join(label('exposure', x) for x in p.exposures) or t('note.none_recorded')}",
            ],
        )
    )

    for level, head in ((Level.HIGH, "note.high"), (Level.LOW, "note.low")):
        items = a.by_level(level)
        sec = Section(t(head, n=len(items)))
        if not items:
            sec.lines.append(t("note.none"))
        for d in items:
            head = f"[Tier {d.tier}] {d.disease.name}"
            if d.category == "insufficient":
                head += f" ({t('level.insufficient')})"
            if d.act_today:
                head += f" - {t('note.act_today')}"
            sec.lines.append(f"## {head}")
            sec.lines += [f"- {r}" for r in _best_reasons(d, t)]
            if d.disease.red_flag:
                sec.lines.append(f"{t('note.red_flag')}: {d.disease.red_flag}")
            sec.lines += [t("safety." + code) for code in d.safety]
            if d.disease.suggested_tests:
                sec.lines.append(f"{t('assess.tests')}: {d.disease.suggested_tests}")
            srcs = _sources(d, t)
            if srcs:
                sec.lines.append(f"{t('note.sources')}:")
                sec.lines += [f"  {s}" for s in srcs]
        sections.append(sec)

    if a.host_alerts:
        host = Section(t("note.host", n=len(a.host_alerts)))
        for h in a.host_alerts:
            host.lines.append(
                f"## [Tier {h.tier} · {t('host.priority.' + h.priority)}] {t('host.' + h.rule, **h.params)}"
            )
            host.lines += [f"- {t('host.kind.' + x.kind)}: {audit_text(x, t)}" for x in h.audit]
        sections.append(host)

    nf = a.by_level(Level.NOT_FLAGGED)
    if nf:
        sections.append(Section(t("note.not_flagged", n=len(nf)), [", ".join(d.disease.name for d in nf)]))
    if fus:
        sections.append(
            Section(t("export.followups"), [f"[{t('priority.' + f.priority)}] {t.followup(f)}" for f in fus])
        )

    generated = f"{t('export.generated')}: {now:%Y-%m-%d %H:%M} UTC"
    if data_checked:
        generated += f" · {data_checked}"
    return ClinicalNote(t("note.title"), generated, sections, t("export.footer"))


def to_text(note: ClinicalNote) -> str:
    out = [note.title.upper(), note.generated, ""]
    for s in note.sections:
        out.append(s.title.upper())
        out += [ln[3:] if ln.startswith("## ") else ln for ln in s.lines]
        out.append("")
    out.append(note.footer)
    return "\n".join(out)


# ---------------------------------------------------------------- PDF --------

# The PDF uses the built-in Helvetica font (no font file, no network), which
# covers Latin-1: English and Spanish text are fine. Other characters are
# replaced by close equivalents so the PDF never fails.
_REPLACE = {
    "–": "-",
    "—": "-",
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "…": "...",
    "→": "->",
    "≥": ">=",
    "≤": "<=",
    "·": "-",
    "•": "-",
    "×": "x",
    "−": "-",
    " ": " ",
}


def _latin1(text: str) -> str:
    text = "".join(_REPLACE.get(c, c) for c in str(text))
    return text.encode("latin-1", "replace").decode("latin-1")


def _pdf_md(text: str) -> str:
    """fpdf2 markdown with scientific names in italics; other markers are escaped."""
    text = _latin1(text)
    for mark in ("**", "__", "--", "~~"):
        text = text.replace(mark, "\\" + mark)
    return _SCI.sub(lambda m: f"__{m.group(0)}__", text)


def to_pdf(note: ClinicalNote) -> bytes:
    from fpdf import FPDF  # imported here so the rest of the app works without it

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(18, 16, 18)
    pdf.add_page()
    navy, muted, red = (13, 43, 82), (90, 100, 112), (160, 40, 40)
    width = pdf.w - pdf.l_margin - pdf.r_margin

    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(*navy)
    pdf.multi_cell(width, 8, _latin1(note.title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*muted)
    pdf.multi_cell(width, 5, _latin1(note.generated), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    for s in note.sections:
        pdf.set_draw_color(200, 208, 218)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 11.5)
        pdf.set_text_color(*navy)
        pdf.multi_cell(width, 6, _latin1(s.title), new_x="LMARGIN", new_y="NEXT")
        for ln in s.lines:
            if ln.startswith("## "):
                pdf.ln(1)
                pdf.set_font("Helvetica", "B", 10.5)
                pdf.set_text_color(*red)
                pdf.multi_cell(width, 5.5, _pdf_md(ln[3:]), new_x="LMARGIN", new_y="NEXT", markdown=True)
                continue
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_text_color(30, 39, 51)
            indent = 4 if ln.startswith(("- ", "  ")) else 0
            pdf.set_x(pdf.l_margin + indent)
            pdf.multi_cell(
                width - indent, 4.8, _pdf_md(ln.strip()), new_x="LMARGIN", new_y="NEXT", markdown=True
            )
        pdf.ln(2)

    pdf.set_font("Helvetica", "I", 8.5)
    pdf.set_text_color(*muted)
    pdf.multi_cell(width, 4.5, _latin1(note.footer), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
