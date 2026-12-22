"""The machine-readable zone, as laid down in ICAO Doc 9303. No image work here."""
import re
from dataclasses import dataclass

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Look-alikes whose values differ by a multiple of ten: a check digit accepts either one.
BLIND = {"S": "8", "8": "S", "G": "6", "6": "G", "L": "1", "1": "L", "E": "4", "4": "E",
         "0": "AU<", "A": "0", "U": "0", "K": "<", "<": "K0"}


def check_digit(text: str) -> str:
    """Weights 7, 3, 1; letters count from 10 and the filler < as zero. Raises ValueError on other characters."""
    total = sum((0 if c == "<" else ALPHABET.index(c)) * (7, 3, 1)[i % 3] for i, c in enumerate(text))
    return str(total % 10)


@dataclass(frozen=True)
class Layout:
    """Where things are, as (line, first, last + 1). A check digit follows number, dob and expiry."""
    name: str
    rows: int
    width: int
    number: tuple[int, int, int]
    dob: tuple[int, int, int]
    expiry: tuple[int, int, int]
    sex: tuple[int, int, int]
    nationality: tuple[int, int, int]
    names: tuple[int, int, int]
    optional: tuple[int, int, int]
    composite: tuple[tuple[int, int, int], ...] = ()  # its digit is the last character of line 2


TD3 = Layout("passport", 2, 44, (1, 0, 9), (1, 13, 19), (1, 21, 27), (1, 20, 21), (1, 10, 13), (0, 5, 44),
             (1, 28, 42), ((1, 0, 10), (1, 13, 20), (1, 21, 43)))
TD2 = Layout("card (two lines)", 2, 36, (1, 0, 9), (1, 13, 19), (1, 21, 27), (1, 20, 21), (1, 10, 13), (0, 5, 36),
             (1, 28, 35), ((1, 0, 10), (1, 13, 20), (1, 21, 35)))
TD1 = Layout("ID card", 3, 30, (0, 5, 14), (1, 0, 6), (1, 8, 14), (1, 7, 8), (1, 15, 18), (2, 0, 30),
             (0, 15, 30), ((0, 5, 30), (1, 0, 7), (1, 8, 15), (1, 18, 29)))
VISA_A = Layout("visa", 2, 44, (1, 0, 9), (1, 13, 19), (1, 21, 27), (1, 20, 21), (1, 10, 13), (0, 5, 44), (1, 28, 44))
VISA_B = Layout("visa", 2, 36, (1, 0, 9), (1, 13, 19), (1, 21, 27), (1, 20, 21), (1, 10, 13), (0, 5, 36), (1, 28, 36))
FIELDS = {"document_number": "number", "dob": "dob", "expiry_date": "expiry"}


@dataclass(frozen=True)
class Zone:
    layout: Layout
    lines: tuple[str, ...]

    def text(self, part: str) -> str:
        line, start, stop = getattr(self.layout, part)
        return self.lines[line][start:stop]

    def number(self) -> tuple[str, str]:
        """(document number, its check digit). Card numbers over nine characters run on into the optional field."""
        line, _, stop = self.layout.number
        text, digit = self.text("number"), self.lines[line][stop]
        rest = self.text("optional").split("<")[0]
        if self.layout in (TD1, TD2) and digit == "<" and len(rest) >= 2:
            return text + rest[:-1], rest[-1]
        return text.rstrip("<"), digit

    def checked(self, field: str) -> tuple[str, bool]:
        """(text, whether its check digit matches) for document_number, dob or expiry_date."""
        if field == "document_number":
            text, digit = self.number()
        else:
            line, _, stop = getattr(self.layout, FIELDS[field])
            text, digit = self.text(FIELDS[field]), self.lines[line][stop]
            if not re.fullmatch("[0-9<]+", text):
                return text, False  # a shifted line; its digit still passes one time in ten
        return text, bool(text.strip("<")) and digit == check_digit(text)

    @property
    def composite_ok(self) -> bool:
        joined = "".join(self.lines[line][start:stop] for line, start, stop in self.layout.composite)
        return bool(joined) and self.lines[1][-1] == check_digit(joined)

    def names(self) -> "Names":
        return parse_names(self.text("names"))


@dataclass(frozen=True)
class Names:
    surname: str
    given: str
    truncated: bool  # the name fills the field (or all but a last gap), so its end may be missing
    odd: bool        # misread filler, a digit, or no separator


def parse_names(field: str) -> Names:
    body = field.rstrip("<")
    surname, separator, given = body.partition("<<")
    # Filler is often misread as K, C, S, E, X or L. Real names have no vowel-less repeats and nothing after a gap.
    odd = (not separator or "<<" in given or field.startswith("<") or any(c.isdigit() for c in body)
           or any(re.fullmatch(r"([KCSEXLG])\1+|[KCSXLG]{2,}|[KCSEXLG]", token) for token in re.split("<+", body)))
    return Names(surname.replace("<", " ").strip(), " ".join(given.replace("<", " ").split()),
                 len(field) - len(body) <= 1, bool(odd))


def clean(text: str) -> str:
    """OCR text to zone characters. Anything that is not one is kept, so that the reading fails visibly."""
    return re.sub(r"\s", "", text).upper().replace("«", "<<").replace("‹", "<").replace("〈", "<")


def fit(text: str, width: int) -> str | None:
    """Make a line the right length by changing its longest run of filler, where readers miscount."""
    missing = width - len(text)
    if missing == 0:
        return text
    runs = sorted(re.finditer("<+", text), key=lambda run: len(run[0]))
    if abs(missing) > 4 or not runs or len(runs[-1][0]) < max(3, 3 - missing):
        return None
    end = runs[-1].end()
    return text[:end] + "<" * missing + text[end:] if missing > 0 else text[:end + missing] + text[end:]


def parse(texts: list[str]) -> Zone | None:
    """Two or three OCR lines to a zone, or None if they do not have the shape of one."""
    texts = [clean(t) for t in texts]
    if len(texts) == 3:
        layout = TD1
    elif len(texts) == 2:
        wide = sum(map(len, texts)) > 80
        if texts[0].startswith("V"):
            layout = VISA_A if wide else VISA_B
        else:
            layout = TD3 if wide else TD2
    else:
        return None
    lines = [fit(t, layout.width) for t in texts]
    if any(line is None or not re.fullmatch("[A-Z0-9<]+", line) for line in lines):
        return None
    if not lines[0][0].isalpha() or (layout is TD3 and lines[0][0] != "P") or (layout in (TD1, TD2) and lines[0][0] not in "IAC"):
        return None
    return Zone(layout, tuple(lines))
