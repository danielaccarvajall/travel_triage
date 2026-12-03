"""The clinical note: a clean summary to paste into, or attach to, the patient record.

Built from the assessment the clinician just ran. It exists only in the
browser session: the app offers it as copyable text and as a PDF generated
in memory, and never saves it.

The note is a list of sections (title + lines). ``to_text`` and ``to_pdf``
render the same content, so the two downloads always agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path

from .i18n import cap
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
    language: str = "en"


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


def free_text_label(f, t, ref) -> str:
    """One finding of the free-text reader, for the clinician: what it means for the rules,
    then the words as written, e.g. 'Symptom: Rash ("itchy rash")'."""
    kind, what = free_text_parts(f, t, ref)
    return f'{kind}: {what} ("{f.phrase}")'


def free_text_parts(f, t, ref) -> tuple[str, str]:
    """(kind, meaning) of a free-text finding, each starting with a capital:
    ("Blood result", "Platelets 85 x10^9/L (low)")."""
    host = ref.settings.get("host", {})
    if f.kind in ("symptom", "exposure", "vaccine"):
        vocab = {"symptom": ref.symptoms, "exposure": ref.exposures, "vaccine": ref.vaccines}[f.kind]
        opt = vocab.get(f.value)
        what = t.label(f.kind, f.value, opt.label if opt else f.value)
    elif f.kind == "no_vaccines":
        what = t("freetext.no_vaccines")
    elif f.kind == "prophylaxis":
        what = t("prophylaxis." + f.value)
    elif f.kind == "pregnancy":
        what = t("yesno." + f.value)
    elif f.kind == "medication":
        what = t(f"freetext.class.{f.value}")
        if f.route:
            what += f" ({t('freetext.route.' + f.route)})"
    elif f.kind == "lab":
        spec = host.get("labs", {}).get(f.value, {})
        name = t(f"freetext.lab.{f.value}")
        if f.number is not None:
            unit = spec.get("unit", "").replace("10^9", "x10^9")
            what = f"{name} {f.number:g} {unit}" + (f" ({t('gp.flag.' + f.flag)})" if f.flag else "")
        else:
            what = f"{name} ({t('gp.flag.' + f.flag)})"
    else:
        what = f.value
    return t.cap("freetext.kind." + f.kind), cap(what)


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
    if "labs" in params:
        params["labs"] = ", ".join(t("freetext.lab." + x) for x in params["labs"])
    return t("host.audit." + line.code, **params)


def _sources(d: DiseaseAssessment, t, country_name) -> list[str]:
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
                place=e.place.display_label(country_name),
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
    if p.free_text:  # read in the free text and added by the clinician
        patient.lines.append(
            f"{t('freetext.added')}: " + "; ".join(free_text_label(f, t, ref) for f in p.free_text)
        )
    sections.append(patient)

    route = Section(t("export.route"))
    for i, s in enumerate(p.route, 1):
        kind = t("route.transit") if s.kind == StopKind.TRANSIT else t("route.stay")
        place = f"{s.place}, {country_name(s.country_code)}" if s.place else country_name(s.country_code)
        extra = ""
        if s.kind == StopKind.TRANSIT and s.left_airport is not None:
            extra = f"; {t('note.left_airport')}: {t('yesno.yes') if s.left_airport else t('yesno.no')}"
        dates = t("note.date_range", start=s.arrived or "?", end=s.left or "?")
        route.lines.append(f"{i}. {place} ({kind}) {dates}{extra}")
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
            tier = t(f"tier.{d.tier}").partition(" · ")[0]
            name = t.disease_field(d.disease, "name")
            if t.lang == "es" and name != d.disease.name:
                name += f" / {d.disease.name}"
            head = f"[{tier}] {name}"
            if d.category == "insufficient":
                head += f" ({t('level.insufficient')})"
            if d.act_today:
                head += f" - {t('note.act_today')}"
            if d.isolate:
                head += f" - {t('note.isolate')}"
            sec.lines.append(f"## {head}")
            sec.lines += [f"- {r}" for r in _best_reasons(d, t)]
            if d.disease.red_flag:
                sec.lines.append(f"{t('note.red_flag')}: {t.disease_field(d.disease, 'red_flag')}")
            sec.lines += [t("safety." + code) for code in d.safety]
            if d.disease.suggested_tests:
                sec.lines.append(f"{t('assess.tests')}: {t.disease_field(d.disease, 'suggested_tests')}")
            for r in d.resistance:
                n = r.note
                sec.lines.append(
                    f"{t('amr.title')} ({t('amr.kind.' + n.kind)}, {t('amr.status.' + n.status)}; "
                    f"{t('amr.where', places=', '.join(r.places))}): {t.amr_field(n, 'finding')} "
                    f"{t.amr_field(n, 'action')} [{n.source}, {n.year}: {n.source_url}]"
                )
            for sig in d.resistance_signals:
                published = sig.published.isoformat() if sig.published else "—"
                sec.lines.append(
                    f'{t("amr.signal_title")}: "{sig.title}" '
                    f"({t('amr.signal', source=sig.source, date=published, authority=t('authority.' + sig.authority))})"
                )
            srcs = _sources(d, t, country_name)
            if srcs:
                sec.lines.append(f"{t('note.sources')}:")
                sec.lines += [f"  {s}" for s in srcs]
        sections.append(sec)

    if a.host_alerts:
        host = Section(t("note.host", n=len(a.host_alerts)))
        for h in a.host_alerts:
            tier = t(f"tier.{h.tier}").partition(" · ")[0]
            host.lines.append(
                f"## [{tier} · {t('host.priority.' + h.priority)}] {t('host.' + h.rule, **h.params)}"
            )
            host.lines += [f"- {t('host.kind.' + x.kind)}: {audit_text(x, t)}" for x in h.audit]
        sections.append(host)

    nf = a.by_level(Level.NOT_FLAGGED)
    if nf:
        sections.append(
            Section(
                t("note.not_flagged", n=len(nf)), [", ".join(t.disease_field(d.disease, "name") for d in nf)]
            )
        )
    if fus:
        sections.append(
            Section(t("export.followups"), [f"[{t('priority.' + f.priority)}] {t.followup(f)}" for f in fus])
        )

    generated = f"{t('export.generated')}: {now:%Y-%m-%d %H:%M} UTC"
    if data_checked:
        generated += f" · {data_checked}"
    footer = t("export.footer")
    if t.lang not in ("en", "es"):
        footer = f"{footer} {t('translation.review')}"
    return ClinicalNote(t("note.title"), generated, sections, footer, t.lang)


_LTR_RUNS = re.compile(
    r"https?://[^\s)]+|\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2} UTC)?|"
    r"\d+(?:[.,]\d+)?(?: *[–-] *\d+(?:[.,]\d+)?| +x10\^\d+/L)"
)


def _isolate_ltr(text: str) -> str:
    return _LTR_RUNS.sub(lambda match: "\u2066" + match[0] + "\u2069", text)


def to_text(note: ClinicalNote) -> str:
    out = [note.title.upper(), note.generated, ""]
    for s in note.sections:
        out.append(s.title.upper())
        out += [ln[3:] if ln.startswith("## ") else ln for ln in s.lines]
        out.append("")
    out.append(note.footer)
    text = "\n".join(out)
    return _isolate_ltr(text) if note.language == "ar" else text


# ---------------------------------------------------------------- PDF --------

FONT_DIR = Path(__file__).with_name("fonts")


@cache
def _font_glyphs(path: Path) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    with TTFont(path, lazy=True) as font:
        return frozenset(font.getBestCmap())


def _pdf_md(text: str) -> str:
    """fpdf2 markdown with scientific names in italics; other markers are escaped."""
    for mark in ("**", "__", "--", "~~"):
        text = text.replace(mark, "\\" + mark)
    return _SCI.sub(lambda m: f"__{m.group(0)}__", text)


def to_pdf(note: ClinicalNote) -> bytes:
    from fpdf import FPDF  # imported here so the rest of the app works without it

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(18, 16, 18)
    pdf.add_page()
    pdf.set_lang("zh-CN" if note.language == "zh" else note.language)
    supported = set(_font_glyphs(FONT_DIR / "NotoSans.ttf"))
    for style, basename in (
        ("", "NotoSans"),
        ("B", "NotoSansBold"),
        ("I", "NotoSansItalic"),
        ("BI", "NotoSansBoldItalic"),
    ):
        pdf.add_font("Noto", style=style, fname=FONT_DIR / f"{basename}.ttf")

    text = to_text(note)
    fallbacks = []
    for family, start, end in (
        ("NotoSansArabic", 0x0600, 0x08FF),
        ("NotoSansDevanagari", 0x0900, 0x097F),
        ("NotoSansSC", 0x2E80, 0xFFFF),
    ):
        if any(start <= ord(c) <= end for c in text):
            path = FONT_DIR / f"{family}.ttf"
            pdf.add_font(family, fname=path)
            supported.update(_font_glyphs(path))
            fallbacks.append(family)
    pdf.set_fallback_fonts(fallbacks, exact_match=False)
    rtl = note.language == "ar"
    pdf.set_text_shaping(direction="rtl" if rtl else None)
    align = "R" if rtl else "L"
    wrapmode = "CHAR" if note.language == "zh" else "WORD"

    def printable(value: str) -> str:
        if rtl:
            value = _isolate_ltr(value)
        # Avoid renderer warnings that would include unsupported patient-entered glyphs.
        return "".join(
            c if ord(c) in supported or c in "\n\u200c\u200d\u2066\u2069" else "\ufffd" for c in value
        )

    navy, muted, red = (13, 43, 82), (90, 100, 112), (160, 40, 40)
    width = pdf.w - pdf.l_margin - pdf.r_margin

    pdf.set_font("Noto", "B", 16)
    pdf.set_text_color(*navy)
    pdf.multi_cell(
        width, 8, printable(note.title), align=align, wrapmode=wrapmode, new_x="LMARGIN", new_y="NEXT"
    )
    pdf.set_font("Noto", "", 9)
    pdf.set_text_color(*muted)
    pdf.multi_cell(
        width, 5, printable(note.generated), align=align, wrapmode=wrapmode, new_x="LMARGIN", new_y="NEXT"
    )
    pdf.ln(2)

    for s in note.sections:
        if pdf.will_page_break(15):
            pdf.add_page()
        pdf.set_draw_color(200, 208, 218)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(2)
        pdf.set_font("Noto", "B", 11.5)
        pdf.set_text_color(*navy)
        pdf.multi_cell(
            width, 6, printable(s.title), align=align, wrapmode=wrapmode, new_x="LMARGIN", new_y="NEXT"
        )
        for ln in s.lines:
            if ln.startswith("## "):
                if pdf.will_page_break(13):
                    pdf.add_page()
                pdf.ln(1)
                pdf.set_font("Noto", "B", 10.5)
                pdf.set_text_color(*red)
                pdf.multi_cell(
                    width,
                    5.5,
                    _pdf_md(printable(ln[3:])),
                    align=align,
                    wrapmode=wrapmode,
                    new_x="LMARGIN",
                    new_y="NEXT",
                    markdown=True,
                )
                continue
            pdf.set_font("Noto", "", 9.5)
            pdf.set_text_color(30, 39, 51)
            indent = 4 if ln.startswith(("- ", "  ")) else 0
            if ln.startswith("- "):
                ln = "• " + ln[2:]
            pdf.set_x(pdf.l_margin + (0 if rtl else indent))
            pdf.multi_cell(
                width - indent,
                4.8,
                _pdf_md(printable(ln.strip())),
                align=align,
                wrapmode=wrapmode,
                new_x="LMARGIN",
                new_y="NEXT",
                markdown=True,
            )
        pdf.ln(2)

    pdf.set_font("Noto", "I", 8.5)
    pdf.set_text_color(*muted)
    pdf.multi_cell(
        width, 4.5, printable(note.footer), align=align, wrapmode=wrapmode, new_x="LMARGIN", new_y="NEXT"
    )
    return bytes(pdf.output())
