"""Entry point for reading one document."""
import re
from datetime import date

import numpy as np

from . import DocumentReading, Reading, arabic, evidence, images, mrz, ocr, printed
from .names import READS

ZONE_TYPES = {"PASSPORT": (mrz.TD3,), "ID_CARD": (mrz.TD1, mrz.TD2)}
TOO_SMALL = 200  # pixels on the long side; no readable document fits


def read_document(pages: list[bytes], doc_type: str, llama_url: str = "") -> DocumentReading:
    """Read what the photos show. Every value quotes the text it came from; what is not found is left out.

    Boxes are fractions of the photo as a browser shows it. Raises `images.UnreadablePhoto` for a file
    that is not a usable JPEG. No error message ever quotes the document.
    """
    if doc_type not in READS:
        raise ValueError("Unknown document type.")
    if not READS[doc_type]:
        return DocumentReading(doc_type)
    photos = [images.load(data, number) for number, data in enumerate(pages, 1)]
    try:
        read = _read(photos, doc_type, date.today())
        if any(name.endswith("_ar") for name in READS[doc_type]):
            read |= arabic.read(photos, llama_url)
    except Exception as error:
        # The hub logs this message, and a library's own wording could contain document text.
        raise RuntimeError(f"The reader failed ({type(error).__name__}).") from None
    return DocumentReading(doc_type, [read[name] for name in READS[doc_type] if name in read])


def _read(photos: list[np.ndarray], doc_type: str, today: date) -> dict[str, Reading]:
    if not any(max(photo.shape[:2]) >= TOO_SMALL for photo in photos):
        return {}
    pages = [ocr.read_page(photo, want_zone=doc_type in ZONE_TYPES) for photo in photos]
    outside = [_outside_zone(page) for page in pages]
    found: dict[str, list[printed.Candidate]] = {}
    for number, (page, rows) in enumerate(zip(pages, outside), 1):
        for name, candidates in printed.find([page.lines[i] for i in rows], doc_type, number, today).items():
            found.setdefault(name, []).extend(candidates)

    zones = [(number, page.zone) for number, page in enumerate(pages, 1) if page.zone]
    out = {}
    if zones:
        # The zone of the expected type first, if there is one.
        at, zone = min(zones, key=lambda z: z[1].repaired.layout not in ZONE_TYPES[doc_type])
        for name in READS[doc_type]:
            candidates = found.pop(name, [])
            if name in mrz.FIELDS:
                out[name] = evidence.checked_field(name, zone, at, candidates, pages, outside, today)
            elif name in ("surname", "given_names"):
                out[name] = evidence.name_field(name, zone, at, candidates, pages)
            elif name in ("sex", "nationality"):
                out[name] = evidence.coded_field(name, zone, at, candidates, pages)
            else:
                found[name] = candidates
        _wrong_document(zones, zone, doc_type, out)
    for name, candidates in found.items():
        if reading := evidence.from_printed(name, candidates, pages):
            out[name] = reading
    evidence.cross_check(out, today)
    if doc_type not in ZONE_TYPES and any(_looks_like_zone(page) for page in pages):
        first = READS[doc_type][0]
        out[first] = out.get(first) or Reading(first, "")
        out[first].level, out[first].note = "D", "This photo looks like a passport or an ID card. Check the document type."
    return {name: reading for name, reading in out.items() if name in READS[doc_type]}


def _outside_zone(page: ocr.Page) -> list[int]:
    """Lines of the printed page. Zone text must not pass for a second, independent reading."""
    import cv2

    rows = []
    for i, line in enumerate(page.lines):
        centre = tuple(float(v) for v in line.quad.mean(0))
        inside = page.zone and any(cv2.pointPolygonTest(np.float32(q), centre, False) >= 0 for q in page.zone.quads)
        if not inside and "<<" not in line.text and line.text.count("<") < 2:
            rows.append(i)
    return rows


def _looks_like_zone(page: ocr.Page) -> bool:
    rows = [mrz.clean(line.text) for line in page.lines]
    return sum(28 <= len(row) <= 46 and "<<" in row and bool(re.fullmatch("[A-Z0-9<]+", row)) for row in rows) >= 2


def _wrong_document(zones, zone: ocr.ZoneReading, doc_type: str, out: dict[str, Reading]) -> None:
    """The phone's document type stands, but a person must see that the photo shows something else."""
    note = ""
    if zone.repaired.layout not in ZONE_TYPES[doc_type]:
        shown = zone.repaired.layout.name
        note = f"The photo shows {'an' if shown[0] in 'AEIO' else 'a'} {shown}, not the chosen document type."
    elif len({z.repaired.number() for _, z in zones}) > 1:
        note = "The pages show two different documents."
    if note:
        for name in ("document_number", "expiry_date"):
            out[name].level, out[name].note = "D", note
