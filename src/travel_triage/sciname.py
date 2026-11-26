"""Italic scientific names (genus and species), as biological convention asks.

``italic_html`` takes text that is already HTML-escaped and wraps each name in
``<em>``; ``italic_md`` does the same with Markdown underscores. A genus is
italic on its own ("Strongyloides serology"); a species name only after its
genus or the genus initial ("P. falciparum"). "spp." stays upright.
"""

from __future__ import annotations

import re

GENERA = (
    "Aedes Anopheles Ascaris Bacillus Borrelia Brucella Burkholderia Coccidioides Corynebacterium "
    "Coxiella Cryptosporidium Culex Cyclospora Echinococcus Entamoeba Francisella Giardia Glossina "
    "Histoplasma Hyalomma Ixodes Legionella Leishmania Leptospira Lutzomyia Mastomys Mycobacterium "
    "Neisseria Onchocerca Orientia Phlebotomus Plasmodium Rickettsia Salmonella Schistosoma Shigella "
    "Strongyloides Taenia Toxocara Treponema Triatoma Trypanosoma Vibrio Wuchereria Yersinia"
).split()
SPECIES = (
    "aegypti albopictus brucei cholerae diphtheriae donovani falciparum gambiense haematobium "
    "infantum japonicum knowlesi malariae mansoni melitensis meningitidis ovale paratyphi pestis "
    "pseudomallei rhodesiense stercoralis tuberculosis typhi vivax"
).split()

_SP = "|".join(SPECIES)
_NAME = re.compile(
    rf"\b(?:(?:{'|'.join(GENERA)})(?:\s+(?:{_SP}))?(?:\s+(?:{_SP}))?|[A-Z][a-z]?\.\s(?:{_SP}))\b"
)


def italic_html(escaped: str) -> str:
    return _NAME.sub(lambda m: f"<em>{m.group(0)}</em>", escaped)


def italic_md(text: str) -> str:
    return _NAME.sub(lambda m: f"_{m.group(0)}_", text)
