"""Find values on the printed page by the French (or English) label beside or above them."""
import re
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from . import dates
from .names import NATIONALITIES
from .ocr import Line

READABLE = 0.70  # Arabic comes out as Latin rubbish with scores under this
CLEAR = 0.94  # on our spoiled test photos about half the lines under this were wrong, and 2 of 350 above it
NAME = "NOM ET PRENOM(S)"

# Field -> its labels. Written from general knowledge of the forms: extend this list when real documents differ.
# A letter in brackets, accents and spaces may be missing on the page.
_IDENTITY = {
    "surname": ["NOM", "NOM DE FAMILLE", "SURNAME", "NOM PATRONYMIQUE"],
    "given_names": ["PRENOM(S)", "GIVEN NAME(S)", "GIVEN NAMES"],
    "dob": ["DATE DE NAISSANCE", "DATE OF BIRTH", "NE(E) LE", "DATE ET LIEU DE NAISSANCE"],
    "sex": ["SEXE", "SEX"],
    "place_of_birth": ["LIEU DE NAISSANCE", "PLACE OF BIRTH", "NE(E) A"],
    "national_number": ["N° D'IDENTIFICATION NATIONAL(E)", "NUMERO D'IDENTIFICATION NATIONAL(E)", "NIN",
                        "N° D'IDENTIFICATION NATIONAL UNIQUE", "NUMERO D'IDENTIFICATION NATIONAL UNIQUE",
                        "N° NATIONAL", "NUMERO NATIONAL", "PERSONAL NO", "N° PERSONNEL"],
    "issue_date": ["DATE DE DELIVRANCE", "DATE OF ISSUE", "DATE D'EMISSION", "DELIVRE(E) LE"],
    "expiry_date": ["DATE D'EXPIRATION", "DATE OF EXPIRY", "DATE DE FIN DE VALIDITE", "EXPIRE LE",
                    "VALABLE JUSQU'AU", "DATE OF EXPIRATION"],
}
LABELS = {
    "PASSPORT": _IDENTITY | {
        "document_number": ["N° DU PASSEPORT", "N° DE PASSEPORT", "PASSEPORT N°", "PASSPORT N°", "PASSPORT NUMBER",
                            "NUMERO DU PASSEPORT", "NUMERO DE PASSEPORT", "N° PASSEPORT"],
        "nationality": ["NATIONALITE", "NATIONALITY"]},
    "ID_CARD": _IDENTITY | {
        "document_number": ["N° DE LA CARTE", "N° DE CARTE", "NUMERO DE LA CARTE", "NUMERO DE CARTE", "CARTE N°",
                            "CARD NUMBER", "CARD NO", "N° DU DOCUMENT", "DOCUMENT NUMBER", "N° CNI", "N° DE LA CNI"]},
    "BIRTH_CERTIFICATE": {k: _IDENTITY[k] for k in ("surname", "given_names", "dob", "national_number")} | {
        "place_of_birth": [*_IDENTITY["place_of_birth"], "A :"],
        "certificate_number": ["ACTE N°", "N° DE L'ACTE", "N° D'ACTE", "NUMERO DE L'ACTE", "ACTE DE NAISSANCE N°"],
        "registration_year": ["ANNEE", "ANNEE D'INSCRIPTION", "ANNEE DE L'ACTE", "ANNEE D'ENREGISTREMENT"],
        "commune": ["COMMUNE DE", "COMMUNE", "APC DE"],
        "father_name": ["FILS (FILLE) DE", "FILS / FILLE DE", "FILS OU FILLE DE", "FILS DE", "FILLE DE", "PERE",
                        "NOM ET PRENOM(S) DU PERE", "NOM DU PERE", "PRENOM DU PERE"],
        "mother_name": ["ET DE", "MERE", "NOM ET PRENOM(S) DE LA MERE", "NOM DE LA MERE"]},
    "FAMILY_BOOK": {
        "booklet_number": ["LIVRET N°", "N° DU LIVRET", "LIVRET DE FAMILLE N°", "NUMERO DU LIVRET"],
        "marriage_date": ["DATE DU MARIAGE", "DATE DE MARIAGE", "MARIAGE CELEBRE LE", "MARIES LE", "MARIAGE LE"]},
    "MARRIAGE_CERTIFICATE": {
        "certificate_number": ["ACTE N°", "N° DE L'ACTE", "N° D'ACTE", "NUMERO DE L'ACTE", "ACTE DE MARIAGE N°"],
        "marriage_date": ["DATE DU MARIAGE", "DATE DE MARIAGE", "MARIAGE CELEBRE LE", "MARIES LE", "MARIAGE LE"],
        "marriage_place": ["LIEU DU MARIAGE", "LIEU DE MARIAGE"]},
}
_COUPLE = {
    "husband_name": [f"{NAME} DE L'EPOUX", f"{NAME} DU MARI", f"{NAME} DE L'EPOUX (MARI)", "L'EPOUX", "EPOUX", "LE MARI",
                     "MARI"],
    "wife_name": [f"{NAME} DE L'EPOUSE", f"{NAME} DE LA FEMME", "L'EPOUSE", "EPOUSE", "LA FEMME"],
    "part_surname": ["NOM"], "part_given": ["PRENOM(S)"],
}
LABELS["FAMILY_BOOK"] |= _COUPLE
LABELS["MARRIAGE_CERTIFICATE"] |= _COUPLE

# Labels whose value we do not want; they keep it from being taken for something else.
OTHER_LABELS = [
    NAME, "NOM D'USAGE", "NOM DE JEUNE FILLE", "NOM D'EPOUSE", "NOM DU PERE", "NOM DE LA MERE", "PRENOM(S) DU PERE",
    "PRENOM(S) DE LA MERE", "TYPE", "CODE DU PAYS", "COUNTRY CODE", "AUTORITE", "AUTHORITY", "TAILLE", "HEIGHT",
    "WILAYA DE", "WILAYA", "DAIRA DE", "DAIRA", "COMMUNE DE", "COMMUNE", "DELIVRE(E) LE", "DELIVRE(E) PAR", "FAIT A",
    "FAIT LE", "NATIONALITE", "NATIONALITY", "SEXE", "SEX", "PROFESSION", "DOMICILE", "ADRESSE", "ADDRESS",
    "MENTIONS MARGINALES", "MENTIONS", "OBSERVATIONS", "SIGNATURE", "SIGNATURE DU TITULAIRE", "GROUPE SANGUIN", "RH",
    "NE(E) LE", "NE(E) A", "DATE DE NAISSANCE", "LIEU DE NAISSANCE", "HEURE", "AGE", "FILS DE", "FILLE DE", "ET DE",
    "ACTE N°", "ANNEE", "N°", "REPUBLIQUE ALGERIENNE DEMOCRATIQUE ET POPULAIRE", "PASSEPORT", "PASSPORT",
    "CARTE NATIONALE D'IDENTITE", "CARTE D'IDENTITE NATIONALE", "EXTRAIT D'ACTE DE NAISSANCE", "ACTE DE NAISSANCE",
    "EXTRAIT D'ACTE DE MARIAGE", "ACTE DE MARIAGE", "LIVRET DE FAMILLE", "L'OFFICIER DE L'ETAT CIVIL",
    "OFFICIER D'ETAT CIVIL", "TEMOINS", "DATE DE DELIVRANCE", "DATE D'EXPIRATION",
]


def _pattern(label: str) -> str:
    out = re.escape(label).replace(r"\(S\)", "\0").replace(r"\(E\)", "\1")
    out = re.sub(r"\\ ", r"\\s*", out)
    out = out.replace("'", r"\s*['’´`‘]?\s*").replace("N°", r"N\s?[°ºO0*]?\.?")
    out = out.replace("\0", r"\s*\(?S?\)?").replace("\1", r"\s*\(?E?\)?")
    return out


def _compile(doc_type: str) -> list[tuple[str | None, re.Pattern]]:
    wanted = [(name, label) for name, labels in LABELS[doc_type].items() for label in labels]
    known = {label for _, label in wanted}
    every = wanted + [(None, label) for label in OTHER_LABELS if label not in known]
    return [(name, re.compile(rf"(?<![A-Z0-9'’]){_pattern(label)}(?![A-Z0-9])")) for name, label in every]


@dataclass
class Found:
    """A label on the page: which field, and where in its line."""
    name: str | None
    line: int
    start: int
    stop: int


@dataclass
class Candidate:
    value: str
    source: str
    page: int
    quads: list[np.ndarray] = field(default_factory=list)
    label: tuple = ()      # which label led here; candidates of one label compete with each other
    doubt: str = ""        # why the text itself may be misread


def _find_labels(lines: list[Line], doc_type: str) -> list[list[Found]]:
    patterns = _compile(doc_type)
    out = []
    for number, line in enumerate(lines):
        text, found, position = dates.plain(line.text), [], 0
        while position < len(text):
            matches = [(m.start(), -m.end(), i, name) for i, (name, p) in enumerate(patterns)
                       if (m := p.search(text, position))]
            if not matches:
                break
            start, stop, _, name = min(matches)  # leftmost, then longest
            stop = -stop
            before, after = text[:start].rstrip(), text[stop:].lstrip()
            # In the middle of a line only "Label :" or "/ Label" counts, or any sentence would do.
            if not before or before[-1] in "/|)" or after[:1] == ":" or (found and before.endswith(":")):
                found.append(Found(name, number, start, stop))
            position = max(stop, position + 1)
        out.append(found)
    return out


# --- what a value of each kind looks like ------------------------------------

_NAME = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœŸ]+(?:[ '’\-]{1,3}[A-Za-zÀ-ÖØ-öø-ÿŒœŸ]+)*")
_PLACE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœŸ][A-Za-zÀ-ÖØ-öø-ÿŒœŸ0-9 '’\-(),./]*")
_SEX = {"M": "M", "F": "F", "MASCULIN": "M", "FEMININ": "F", "MALE": "M", "FEMALE": "F", "M/M": "M", "F/F": "F",
        "HOMME": "M", "FEMME": "F"}


def value_of(name: str, text: str, today: date) -> str | None:
    """The value in a piece of text if it is of the right kind. Never repairs anything."""
    text = text.strip(" :.,;|_–—-")
    if name in ("dob", "issue_date", "expiry_date", "marriage_date"):
        found = [d for d, _, _ in dates.find(text) if dates.plausible(name, d, today)]
        return found[0].isoformat() if len(found) == 1 else None
    if name in ("surname", "given_names", "father_name", "mother_name", "husband_name", "wife_name", "part_surname",
                "part_given"):
        return text.replace("’", "'") if len(text) >= 2 and _NAME.fullmatch(text) else None
    if name in ("place_of_birth", "commune", "marriage_place"):
        return text.replace("’", "'") if len(text) >= 2 and _PLACE.fullmatch(text) else None
    compact = re.sub(r"\s", "", text)
    if name == "document_number":
        compact = compact.upper()
        return compact if re.fullmatch(r"[A-Z0-9]{6,14}", compact) and sum(map(str.isdigit, compact)) >= 3 else None
    if name == "national_number":
        return compact if re.fullmatch(r"\d{18}", compact) else None
    if name in ("certificate_number", "booklet_number"):
        return compact if re.fullmatch(r"\d{1,8}(/\d{2,4})?", compact) else None
    if name == "registration_year":
        return compact if re.fullmatch(r"(19|20)\d\d", compact) and int(compact) <= today.year else None
    if name == "sex":
        return _SEX.get(dates.plain(compact))
    if name == "nationality":
        plain = dates.plain(compact)
        return NATIONALITIES.get(plain) or (plain if plain in NATIONALITIES.values() else None)
    raise ValueError(name)


def doubt_about(value: str, score: float) -> str:
    """A reason to distrust the text itself, whatever the page around it says."""
    if score < CLEAR:
        return "The print is hard to read. Check every letter."
    if re.search(r"[a-zà-ÿ][A-ZÀ-Þ]|[A-ZÀ-Þ]{2}[a-zà-ÿ]", value):
        return "A space seems to be missing. Check the photo."
    return ""


# --- where values stand ------------------------------------------------------

class _Layout:
    """Distances measured along the direction of the text, so a tilted photo makes no difference."""

    def __init__(self, lines: list[Line]):
        self.quads = [line.quad for line in lines]
        vectors = np.array([q[1] - q[0] for q in self.quads]) if lines else np.zeros((0, 2))
        self.length = np.linalg.norm(vectors, axis=1)
        self.height = np.array([(np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2 for q in self.quads])
        long = self.length > 6 * self.height if lines else np.zeros(0, bool)
        angles = np.arctan2(vectors[:, 1], vectors[:, 0]) if lines else np.zeros(0)
        typical = float(np.median(angles[long])) if long.any() else 0.0
        self.angle = np.where(long, angles, typical)

    def seen_from(self, a: int, b: int) -> tuple[float, float, float]:
        """Of line b, from line a's left edge: (start along the line, distance below, end), in line heights."""
        along = np.array([np.cos(self.angle[a]), np.sin(self.angle[a])])
        down = np.array([-along[1], along[0]])
        left = (self.quads[a][0] + self.quads[a][3]) / 2
        start, end = (self.quads[b][0] + self.quads[b][3]) / 2 - left, (self.quads[b][1] + self.quads[b][2]) / 2 - left
        unit = max(self.height[a], self.height[b])
        return float(start @ along / unit), float(start @ down / unit), float(end @ along / unit)


def find(lines: list[Line], doc_type: str, page: int, today: date) -> dict[str, list[Candidate]]:
    """Candidate values for each field, each with the text and place it came from."""
    if doc_type not in LABELS:
        return {}
    labels, layout = _find_labels(lines, doc_type), _Layout(lines)
    out: dict[str, list[Candidate]] = {}

    def add(name: str, value: str, source: str, line: int, label: Found) -> None:
        out.setdefault(name, []).append(Candidate(
            value, source, page, [lines[line].quad], (page, label.line, label.start), doubt_about(value, lines[line].score)))

    for found, line in zip(labels, lines):
        for index, label in enumerate(found):
            following = found[index + 1] if index + 1 < len(found) else None
            rest = line.text[label.stop:following.start if following else None].strip()
            if label.name is None or (following and following.name == label.name and not re.sub(r"[/\s:|]", "", rest)):
                continue  # not wanted, or "Nom / Surname": the second half carries the value
            colon = rest.startswith(":")
            if not colon and (rest.startswith("/") or any(f.name == label.name for f in found[:index])):
                # "Nom / Surname", then perhaps Arabic that came out as Latin rubbish. Only a colon ends such a label.
                rest, colon = rest.partition(":")[2], ":" in rest
            rest = rest.strip(" :.-–—_/")
            if label.name == "dob" and dates.find(rest) and (born_at := re.search(r"\s[àÀaA]\s*:?\s+(\D+)$", rest)):
                if place := value_of("place_of_birth", born_at[1], today):
                    add("place_of_birth", place, born_at[1], label.line, label)
                rest = rest[:born_at.start()]
            if value := value_of(label.name, rest, today):
                add(label.name, value, rest, label.line, label)
            if following or (rest and colon):
                continue
            # Without a colon it is not certain where the value stands. If two places give two values, that shows.
            for value, i in _near(label, layout, lines, labels, today):
                add(label.name, value, lines[i].text, i, label)
    _join_couple(out, labels, layout)
    return out


def _near(label: Found, layout: _Layout, lines: list[Line], labels: list[list[Found]], today: date):
    """The closest line to the right of a label and the closest one under it, if they hold the right kind of value.

    Never look past the closest line: if it is another label or unreadable, there is no value.
    """
    right, below = [], []
    for i in range(len(lines)):
        if i == label.line:
            continue
        start, down, _ = layout.seen_from(label.line, i)
        width = layout.length[label.line] / max(layout.height[label.line], layout.height[i])
        if abs(down) < 0.55 and width - 0.5 < start < width + 12:
            right.append((start, i))
        elif 0.55 <= down < 2.6 and -1.5 < start < max(width, 2):
            below.append((down + 0.3 * abs(start), i))
    for group in (right, below):
        if group:
            i = min(group)[1]
            if not labels[i] and lines[i].score >= READABLE and (value := value_of(label.name, lines[i].text, today)):
                yield value, i


def _join_couple(out: dict[str, list[Candidate]], labels: list[list[Found]], layout: _Layout) -> None:
    """A booklet prints "Nom" and "Prénoms" under the headings "Époux" and "Épouse". Put each pair together."""
    headings = [f for found in labels for f in found if f.name in ("husband_name", "wife_name")]
    people: dict[int, dict[str, list[Candidate]]] = {}
    for part in ("part_surname", "part_given"):
        for candidate in out.pop(part, []):
            above = []
            for number, heading in enumerate(headings):
                start, down, _ = layout.seen_from(candidate.label[1], heading.line)
                if down < -0.5:
                    above.append((abs(start) - down, number))
            if above:
                people.setdefault(min(above)[1], {}).setdefault(part, []).append(candidate)
    for number, found in people.items():
        surname, given = found.get("part_surname", []), found.get("part_given", [])
        if len(surname) == len(given) == 1:
            a, b, heading = surname[0], given[0], headings[number]
            out.setdefault(heading.name, []).append(Candidate(
                f"{a.value} {b.value}", f"{a.source} / {b.source}", a.page, a.quads + b.quads,
                (a.page, heading.line, heading.start), a.doubt or b.doubt))
