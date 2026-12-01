"""Unicode matching helpers shared by the local gazetteer and disease matcher."""

import unicodedata as ud

_ARABIC_VARIANTS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ی": "ي", "ک": "ك"})


def normalise(text: str, *, case_sensitive: bool = False) -> str:
    """Fold Latin accents and Arabic vocalisation while preserving Indic vowel signs."""
    text = ud.normalize("NFKC", text).translate(_ARABIC_VARIANTS)
    if not case_sensitive:
        text = text.casefold()
    chars = []
    latin = False
    for char in ud.normalize("NFD", text):
        category = ud.category(char)
        name = ud.name(char, "")
        if category == "Cf" or char == "ـ":
            continue
        if category.startswith("M"):
            if latin or name.startswith("ARABIC "):
                continue
        else:
            latin = name.startswith("LATIN ")
        chars.append("'" if char in "‘’" else char)
    return ud.normalize("NFC", "".join(chars))


def name_key(text: str) -> str:
    """Normalise place and country names, retaining combining marks in Indic words."""
    return " ".join("".join(c if ud.category(c)[0] in "LMN" else " " for c in normalise(text)).split())


def is_han(char: str) -> bool:
    return ud.name(char, "").startswith("CJK UNIFIED IDEOGRAPH")


def is_word(char: str) -> bool:
    return ud.category(char)[0] in "LMN" or char == "_"
