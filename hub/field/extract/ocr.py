"""The two OCR engines. Both models ship inside the installed packages; nothing is ever downloaded.

FastMRZ reads machine-readable zones, PP-OCRv6 (through RapidOCR) reads all other Latin text.
"""
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

from . import mrz

DETECT_SIDE = 2000  # finding lines works at this size; reading them uses the full photo


@dataclass
class Line:
    text: str
    quad: np.ndarray  # corners from top left, clockwise, in pixels of the upright page
    score: float


@dataclass
class ZoneReading:
    """One zone read by both engines, before anybody repairs anything."""
    first: mrz.Zone | None            # FastMRZ, exactly as its network saw it
    repaired: mrz.Zone                # FastMRZ after it used the check digits to correct characters
    second: mrz.Zone | None           # PP-OCRv6 on the same print
    doubts: dict[tuple[int, int], str]  # (line, column) -> other characters the network thought possible
    quads: list[np.ndarray]


@dataclass
class Page:
    lines: list[Line]
    zone: ZoneReading | None
    turn: int           # quarter turns anticlockwise that made the photo upright
    size: tuple[int, int]  # width, height after turning


@cache
def _text_engine():
    import rapidocr

    models = Path(rapidocr.__file__).parent / "models"
    paths = {task: models / f"PP-OCRv6_{task}_small.onnx" for task in ("det", "rec")}
    for path in paths.values():
        if not path.is_file():
            raise RuntimeError(f"The OCR model {path.name} is missing. Install the hub again.")
    # Naming the files outright matters: otherwise RapidOCR downloads a model it thinks is wrong.
    return rapidocr.RapidOCR(params={
        "Global.log_level": "critical", "Global.max_side_len": DETECT_SIDE,
        "EngineConfig.onnxruntime.intra_op_num_threads": int(os.environ.get("OMP_NUM_THREADS") or -1),
        "Det.model_path": str(paths["det"]), "Rec.model_path": str(paths["rec"])})


@cache
def _zone_engine():
    from fastmrz import FastMRZ

    return FastMRZ()


def _find(bgr: np.ndarray) -> np.ndarray:
    found = _text_engine()(bgr, use_det=True, use_cls=False, use_rec=False)
    return np.zeros((0, 4, 2), np.float32) if found.boxes is None else np.asarray(found.boxes, np.float32)


def _crop(bgr: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Cut out one line and straighten it."""
    import cv2

    width = max(np.linalg.norm(quad[1] - quad[0]), np.linalg.norm(quad[2] - quad[3]))
    height = max(np.linalg.norm(quad[3] - quad[0]), np.linalg.norm(quad[2] - quad[1]))
    shrink = min(1.0, 64 / max(height, 1))  # the network looks at 48 pixels, so more is wasted
    size = max(8, round(width * shrink)), max(8, round(height * shrink))
    target = np.float32([[0, 0], [size[0], 0], [size[0], size[1]], [0, size[1]]])
    matrix = cv2.getPerspectiveTransform(np.float32(quad), target)
    return cv2.warpPerspective(bgr, matrix, size, flags=cv2.INTER_AREA if shrink < 0.6 else cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)


def _recognise(crop: np.ndarray) -> tuple[str, float]:
    found = _text_engine()(crop, use_det=False, use_cls=False, use_rec=True)
    return (found.txts[0].strip(), float(found.scores[0])) if found.txts else ("", 0.0)


def _turn_points(points: np.ndarray, turn: int, width: float, height: float) -> np.ndarray:
    """Follow np.rot90(image, turn)."""
    x, y = points[..., 0], points[..., 1]
    return np.stack([(x, y), (y, width - x), (width - x, height - y), (height - y, x)][turn], axis=-1)


def _order(quad: np.ndarray) -> np.ndarray:
    """Corners from top left, clockwise."""
    total, difference = quad.sum(1), quad[:, 0] - quad[:, 1]
    return quad[[total.argmin(), difference.argmax(), total.argmax(), difference.argmin()]]


def _sides(quads: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.ptp(quads[..., 0], axis=1), np.ptp(quads[..., 1], axis=1)


def _upright(bgr: np.ndarray, quads: np.ndarray) -> int:
    """How many quarter turns make the text read left to right.

    RapidOCR's own direction model is not used: it turned a zone line upside down in testing.
    """
    import cv2

    width, height = _sides(quads)
    long = np.maximum(width, height) > 2 * np.minimum(width, height)
    if not long.any():
        return 0
    turn = int(height[long & (height > width)].sum() > width[long & (width > height)].sum())
    turned = np.rot90(bgr, turn)
    quads = np.stack([_order(q) for q in _turn_points(quads, turn, bgr.shape[1], bgr.shape[0])])
    width, height = _sides(quads)
    sample = [i for i in np.argsort(-width) if width[i] > 3 * height[i]][:6]
    votes = 0.0
    for i in sample:
        crop = _crop(turned, quads[i])
        votes += _recognise(crop)[1] - _recognise(cv2.rotate(crop, cv2.ROTATE_180))[1]
    return turn + 2 * (votes < 0)


def _zone(bgr: np.ndarray) -> ZoneReading | None:
    import cv2
    from fastmrz.detector import warp_line
    from fastmrz.parser import CHARSET
    from fastmrz.recognizer import LINE_H, LINE_W

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    engine = _zone_engine()
    # The public call returns text that was already corrected to satisfy the check digits, and does
    # not say so. `_read` gives the place of the lines; reading them again gives the raw characters.
    found = engine._read(gray)
    repaired = found and mrz.parse(found.lines)
    if not repaired:
        return None
    raw = engine.recognizer([warp_line(gray, q, LINE_W, LINE_H, flip=found.flip) for q in found.quads])
    first = mrz.parse([text for text, _, _ in raw])
    doubts = {}
    if first:
        for row, (text, chances, _) in enumerate(raw):
            if len(text) == first.layout.width:
                for column, chance in enumerate(chances):
                    others = [CHARSET[i] for i in np.flatnonzero(np.array(chance) > 0.02) if CHARSET[i] != text[column]]
                    if others:
                        doubts[row, column] = "".join(others)
    quads = [np.float32(q)[[2, 3, 0, 1]] if found.flip else np.float32(q) for q in found.quads]
    second = mrz.parse([_recognise(_crop(bgr, q))[0] for q in quads])
    return ZoneReading(first, repaired, second, doubts, quads)


def read_page(rgb: np.ndarray, want_zone: bool) -> Page:
    import cv2

    cv2.setNumThreads(int(os.environ.get("OMP_NUM_THREADS") or 0) or cv2.getNumberOfCPUs())
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    quads = _find(bgr)
    turn = _upright(bgr, quads)
    if turn:
        quads = np.stack([_order(q) for q in _turn_points(quads, turn, bgr.shape[1], bgr.shape[0])])
        bgr = np.ascontiguousarray(np.rot90(bgr, turn))
    lines = []
    for quad in quads:
        text, score = _recognise(_crop(bgr, quad))
        if text:
            lines.append(Line(text, quad, score))
    return Page(lines, _zone(bgr) if want_zone else None, turn, (bgr.shape[1], bgr.shape[0]))


def box_on_photo(quads: list[np.ndarray], page: Page) -> list[float]:
    """The rectangle around some lines as fractions of the photo as a browser shows it."""
    points = np.concatenate(quads) / np.array(page.size, float)
    points = _turn_points(points, -page.turn % 4, 1, 1)
    low, high = points.min(0).clip(0, 1), points.max(0).clip(0, 1)
    return [round(float(v), 4) for v in (*low, *high)]
