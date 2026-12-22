import unicodedata
import re

def accent_strip(text: str) -> str:
    """Remove accents and diacritics from text."""
    if not text:
        return ""
    text = str(text)
    # NFD decomposes characters into base + accent, then filter out accents
    return "".join(c for c in unicodedata.normalize('NFD', text) if unicodedata.category(c) != 'Mn')

def name_normalize(name: str) -> str:
    """Normalize a person's name: uppercase, stripped accents, clean whitespace.

    Letters of every script are kept. An ASCII-only filter would turn a name
    written in Arabic into "", which can never match and so creates a new
    person on every upload.
    """
    if not name:
        return ""
    # accent_strip also removes Arabic vowel marks and folds hamza'd alefs.
    name = accent_strip(name).upper()
    # Tatweel is decoration; alef wasla and alef maqsura are spelling variants.
    name = name.replace("\u0640", "").replace("\u0671", "\u0627").replace("\u0649", "\u064a")
    # Replace anything that is not a letter, digit, space or hyphen with space
    name = re.sub(r'[^\w\-\s]|_', ' ', name)
    # Collapse multiple spaces
    name = re.sub(r'\s+', ' ', name).strip()
    return name
