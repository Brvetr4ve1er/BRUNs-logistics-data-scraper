"""Decide what to believe, and how much. Pure logic: every rule here has a test.

A  a check digit passes and the printed page independently says the same
B  two independent readings agree
C  one reading
D  conflict, repair or doubt
"""
import re
from dataclasses import dataclass
from datetime import date

import numpy as np

from . import Reading, dates, mrz
from .names import COUNTRIES
from .ocr import Page, ZoneReading, box_on_photo
from .printed import Candidate, doubt_about


def _reading(name: str, value: str, level: str, note: str, source: str, page: int | None, quads, pages) -> Reading:
    box = box_on_photo(quads, pages[page - 1]) if quads and page else None
    return Reading(name, value, level, source, page, box, note)


def from_printed(name: str, candidates: list[Candidate], pages: list[Page]) -> Reading | None:
    """Judge a field that only the printed page shows."""
    if not candidates:
        return None
    first, values = candidates[0], list(dict.fromkeys(c.value for c in candidates))
    if len(values) > 1:
        level, note = "D", f"Two readings differ: {values[0]} / {values[1]}. Check the photo."
    elif all(c.doubt for c in candidates):
        level, note = "D", first.doubt
    elif len({c.label for c in candidates}) > 1:
        level, note = "B", "Printed twice, both the same."
    else:
        level, note = "C", ""
    return _reading(name, first.value, level, note, first.source, first.page, first.quads, pages)


# --- the zone ----------------------------------------------------------------

def _span(zone: ZoneReading, name: str) -> tuple[int, int, int]:
    part = {"surname": "names", "given_names": "names", "document_number": "number", "expiry_date": "expiry"}
    return getattr(zone.repaired.layout, part.get(name, name))


def _place(zone: ZoneReading, name: str) -> tuple[str, list[np.ndarray]]:
    """The characters of a field in the zone, and where they stand."""
    line, start, stop = _span(zone, name)
    quad, width = zone.quads[line], zone.repaired.layout.width
    corners = [quad[0] + (quad[1] - quad[0]) * at / width for at in (start, stop)]
    bottom = [quad[3] + (quad[2] - quad[3]) * at / width for at in (stop, start)]
    text = (zone.first or zone.repaired).lines[line][start:stop]
    return text.rstrip("<") or text, [np.array([*corners, *bottom])]


@dataclass
class _Checked:
    """A number or date from the zone, before the printed page is looked at."""
    text: str
    trouble: str = ""     # why it cannot be believed as it stands
    whole: bool = False   # the composite check digit passes too
    twice: bool = False   # both engines read exactly this


def _checked(zone: ZoneReading, name: str) -> _Checked:
    """Prefer what was really read over what FastMRZ corrected. Two readings that both pass are a conflict."""
    raw = [z for z in (zone.first, zone.second) if z and z.layout is zone.repaired.layout]
    passing = [z for z in raw if z.checked(name)[1]]
    texts = {z.checked(name)[0] for z in passing}
    if len(texts) > 1:
        return _Checked(passing[0].checked(name)[0],
                        "Two readings of the bottom lines differ, and the check digit accepts both.")
    if texts:
        return _Checked(texts.pop(), whole=any(z.composite_ok for z in passing), twice=len(passing) == 2)
    text, ok = zone.repaired.checked(name)
    return _Checked(text, "A character in the bottom lines was unclear and had to be worked out." if ok
                    else "The check digit in the bottom lines does not match.")


def _blind_doubt(zone: ZoneReading, name: str) -> bool:
    """The network hesitated between two characters that the check digit cannot tell apart."""
    line, start, stop = _span(zone, name)
    return bool(zone.first) and any(
        set(others) & set(mrz.BLIND.get(zone.first.lines[line][column], ""))
        for (row, column), others in zone.doubts.items() if row == line and start <= column < stop)


def _anywhere(name: str, text: str, pages: list[Page], outside: list[list[int]], today: date) -> list[Candidate]:
    """Print without a label that says exactly what the zone says."""
    out = []
    for number, (page, rows) in enumerate(zip(pages, outside), 1):
        for i in rows:
            line = page.lines[i]
            if name == "document_number":
                hits = [text] if text in re.split(r"[^A-Z0-9]+", line.text.upper()) else []
            else:
                hits = [d.isoformat() for d, _, _ in dates.find(line.text)
                        if f"{d:%y%m%d}" == text and dates.plausible(name, d, today)]
            out += [Candidate(hit, line.text, number, [line.quad], ("anywhere", number, i), doubt_about(hit, line.score))
                    for hit in hits]
    return out


def checked_field(name: str, zone: ZoneReading, at: int, candidates: list[Candidate], pages: list[Page],
                  outside: list[list[int]], today: date) -> Reading:
    """Document number, birth date or expiry date: the zone and the printed page together.

    `at` is the page with the zone; `outside` lists the lines of each page that are not part of it.
    """
    bottom, is_date = _checked(zone, name), name != "document_number"
    if is_date:
        day, certain = dates.from_zone(bottom.text, name, today)
        value = day.isoformat() if day else ""
    else:
        value, certain = bottom.text.replace("<", ""), "<" not in bottom.text

    expected = bottom.text if is_date else value

    def matches(c: Candidate) -> bool:
        return (c.value[2:].replace("-", "") if is_date else c.value) == expected

    # A label may lead to a wrong neighbour as well as to the value, so it only
    # contradicts the zone when nothing it leads to agrees.
    labels = {c.label for c in candidates}
    contradicted = labels != {c.label for c in candidates if matches(c)}
    agreeing = sorted((c for c in candidates or _anywhere(name, bottom.text, pages, outside, today) if matches(c)),
                      key=lambda c: bool(c.doubt))
    # With two sound readings the printed one is quoted; a zone in trouble gives way to the page.
    printed = agreeing[0] if agreeing else candidates[0] if candidates and (bottom.trouble or not value) else None
    if printed:
        value, source, page, quads = printed.value, printed.source, printed.page, printed.quads
    else:
        (source, quads), page = _place(zone, name), at
    if not value:
        unknown = bottom.trouble or "The bottom lines give no full date. Only part of it may be known."
        return Reading(name, "", "D", note=unknown)

    if contradicted:
        other = next(c.value for c in candidates if not matches(c))
        level, note = "D", f"The page prints {other}, the bottom lines say {bottom.text}. Check the photo."
    elif bottom.trouble:
        level, note = "D", bottom.trouble
    elif agreeing and bottom.whole and not printed.doubt:
        level, note = "A", ""
    elif agreeing:
        level, note = "B", printed.doubt or "The last check digit of the bottom lines does not match."
    elif not certain:
        level, note = "D", ("The bottom lines give two digits for the year, so the century is a guess." if is_date
                            else "The bottom lines show a gap inside the number.")
    elif is_date:
        level, note = "B" if bottom.twice and bottom.whole else "C", "Read from the bottom lines only."
    elif _blind_doubt(zone, name):
        level, note = "D", "One character could be another that looks alike. Check every character."
    else:
        level, note = "C", "Only in the bottom lines. Their check digit cannot tell 8 from S, 6 from G or 1 from L."
    return _reading(name, value, level, note, source, page, quads, pages)


def _letters(name: str) -> str:
    """A name without accents, gaps and marks, to compare print with zone."""
    return re.sub(r"[^A-Z0-9]", "", dates.plain(name.upper().replace("Œ", "OE").replace("Æ", "AE")))


def _spellings(name: str) -> list[list[str]]:
    """The ways a zone may split a printed name into words: D'ESSAI is DESSAI or D ESSAI."""
    return [[_letters(word) for word in re.split(r"[ \-]+", name.replace("’", "'").replace("'", mark))]
            for mark in ("", " ")]


def name_field(name: str, zone: ZoneReading, at: int, candidates: list[Candidate], pages: list[Page]) -> Reading:
    """Surname or given names. The printed spelling wins; the zone only confirms it. Never level A."""
    names = [z.names() for z in (zone.first, zone.repaired, zone.second) if z]
    read = [n.surname if name == "surname" else n.given for n in names]
    truncated = names[0].truncated
    if not candidates:
        if not read[0]:
            return Reading(name, "", "D", note="The bottom lines show no such name.")
        sure = not names[0].odd and not truncated and read[0] == read[1]
        note = "Only in the bottom lines, which drop accents, hyphens and apostrophes. Compare with the printed name."
        if truncated:
            note = "The name fills the bottom line, so its end may be missing. Use the printed name."
        source, quads = _place(zone, name)
        return _reading(name, read[0], "C" if sure else "D", note, source, at, quads, pages)

    def agrees(c: Candidate, other: str) -> bool:
        printed, other = _letters(c.value), _letters(other)
        return printed == other or (truncated and len(other) >= 3 and printed.startswith(other))

    best = next((c for c in candidates if any(agrees(c, r) for r in read)), None)
    if best is None:
        best, level = candidates[0], "D"
        note = f"The page prints {best.value}, the bottom lines say {read[0] or 'nothing'}. Check the photo."
    elif best.doubt:
        level, note = "D", best.doubt
    elif not any(_letters(best.value) == _letters(r) for r in read):
        level, note = "C", "The bottom lines cut this name short, so only its start is confirmed."
    elif not any(r.split() in _spellings(best.value) for r in read):
        level, note = "D", f"Check the spaces: the bottom lines say {read[0]}."
    else:
        level, note = "B", ""
    return _reading(name, best.value, level, note, best.source, best.page, best.quads, pages)


def coded_field(name: str, zone: ZoneReading, at: int, candidates: list[Candidate], pages: list[Page]) -> Reading:
    """Sex and nationality. No check digit covers them, so never level A."""
    read = [z.text(name).rstrip("<") for z in (zone.first, zone.repaired, zone.second) if z]
    value = read[0] if read[0] in (COUNTRIES if name == "nationality" else {"M", "F"}) else ""
    agreeing = [c for c in candidates if c.value == value]
    if candidates:
        best = (agreeing or candidates)[0]
        level, note = "B", ""
        if not agreeing:
            level = "D"
            note = (f"The page prints {best.value}, the bottom lines say {value}. Check the photo." if value
                    else "The bottom lines are unclear here.")
        return _reading(name, best.value, level, note, best.source, best.page, best.quads, pages)
    if not value:
        return Reading(name, "", "D", note="The bottom lines are unclear here." if read[0] else "Not stated.")
    source, quads = _place(zone, name)
    level = "D" if read[0] != read[1] else "B" if len(set(read)) == 1 and len(read) == 3 else "C"
    return _reading(name, value, level, "Read from the bottom lines only.", source, at, quads, pages)


# --- the national number -----------------------------------------------------

def national_number_conflicts(number: str, birth_year: int | None = None, record_year: int | None = None,
                              certificate: str = "", today: date | None = None) -> list[str]:
    """Fields that disagree with the 18 digits (decree 23-316): 2 flags, year (3), commune (4), record (5), series, key.

    It is only ever used to find conflicts, never to fill a field.
    """
    today = today or date.today()
    year = int(number[2:5])
    year += 2000 if year <= today.year - 2000 else 1000
    conflicts = []
    if birth_year and year != birth_year:
        conflicts.append("dob")
    if record_year and year != record_year:
        conflicts.append("registration_year")
    if (digits := certificate.split("/")[0]).isdigit() and int(digits) != int(number[9:14]):
        conflicts.append("certificate_number")
    return conflicts


def cross_check(readings: dict[str, Reading], today: date) -> None:
    """Lower fields that contradict each other to D. Changes no value."""
    def value(name):
        return readings[name].value if name in readings else ""

    def doubt(name, note):
        if readings[name].level != "D":  # an earlier doubt keeps its own note
            readings[name].level, readings[name].note = "D", note

    number = value("national_number")
    if number:
        conflicts = national_number_conflicts(
            number, int(value("dob")[:4] or 0), int(value("registration_year") or 0), value("certificate_number"), today)
        for name in conflicts:
            doubt(name, "This does not match the national number. Check both.")
        if conflicts:
            doubt("national_number", "This does not match the birth year or the record number. Check both.")
    order = [n for n in ("dob", "issue_date", "expiry_date") if value(n)]
    for earlier, later in zip(order, order[1:]):
        if value(earlier) >= value(later):
            doubt(earlier, "The dates are in the wrong order.")
            doubt(later, "The dates are in the wrong order.")
    if value("dob") and value("registration_year") and value("registration_year") < value("dob")[:4]:
        doubt("dob", "The record is older than the birth.")
        doubt("registration_year", "The record is older than the birth.")

