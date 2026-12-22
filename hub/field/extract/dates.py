"""Dates as they are printed on Algerian and French documents."""
import re
import unicodedata
from datetime import date

MONTHS = {name: number for number, names in enumerate("""
JANVIER JANUARY JANV JAN|FEVRIER FEBRUARY FEVR FEV FEB|MARS MARCH MAR|AVRIL APRIL AVR APR|MAI MAY|JUIN JUNE JUN
JUILLET JULY JUIL JUL|AOUT AUGUST AUG|SEPTEMBRE SEPTEMBER SEPT SEP|OCTOBRE OCTOBER OCT|NOVEMBRE NOVEMBER NOV
DECEMBRE DECEMBER DEC""".replace("\n", "|").strip("|").split("|"), 1) for name in names.split()}

_SEP = r"\s?[/.\-\s]\s?"
_NUMERIC = re.compile(rf"(?<![\d/.\-])(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}(\d{{4}})(?![\d]|[/.\-]\d)")
_YEAR_FIRST = re.compile(r"(?<![\d/.\-])(\d{4})([/.\-])(\d{1,2})\2(\d{1,2})(?!\d|[/.\-]\d)")
_WORDS = re.compile(r"(?<!\d)(\d{1,2})\s?(?:ER\b)?\s?([A-Z]{3,9})\.?(?:\s?/\s?([A-Z]{3,9})\.?)?\s?(\d{4})(?!\d)")


def plain(text: str) -> str:
    """Upper case without accents, and exactly as long as the input, so positions still match."""
    return "".join((unicodedata.normalize("NFD", c)[0].upper() or c)[0] for c in text)


def find(text: str) -> list[tuple[date, int, int]]:
    """Every full date in the text with its position. Impossible dates and two-digit years are left out."""
    text, found = plain(text), []
    for match in _NUMERIC.finditer(text):
        if {len(match[1]), len(match[2])} == {1, 2} and "0" in (match[1][0], match[2][0]):
            continue  # "5/03/1985" on a form that pads with zeros: a digit was lost
        found.append((match, match[3], int(match[2]), match[1]))
    for match in _YEAR_FIRST.finditer(text):
        found.append((match, match[1], int(match[3]), match[4]))
    for match in _WORDS.finditer(text):
        month = MONTHS.get(match[2])
        if month and MONTHS.get(match[3] or match[2]) == month:
            found.append((match, match[4], month, match[1]))
    out = []
    for match, year, month, day in found:
        try:
            out.append((date(int(year), month, int(day)), match.start(), match.end()))
        except ValueError:
            continue
    return sorted(out, key=lambda item: item[1])


def plausible(field: str, value: date, today: date) -> bool:
    if field == "expiry_date":
        return 1980 <= value.year <= today.year + 20
    return 1900 <= value.year and value <= today


def from_zone(text: str, field: str, today: date) -> tuple[date | None, bool]:
    """YYMMDD from a machine-readable zone to (date, whether the century is certain)."""
    if not re.fullmatch(r"\d{6}", text):
        return None, False
    year, month, day = int(text[:2]), int(text[2:4]), int(text[4:])
    options = []
    for century in (2000, 1900):
        try:
            value = date(century + year, month, day)
        except ValueError:
            continue
        # Machine-readable documents began in the 1980s, and nobody travels at 115.
        if plausible(field, value, today) and (field == "expiry_date" or today.year - value.year <= 115):
            options.append(value)
    return (options[0], len(options) == 1) if options else (None, False)
