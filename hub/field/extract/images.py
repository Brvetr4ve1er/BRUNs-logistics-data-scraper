"""Open an untrusted photo without letting it hurt the computer."""
import io
import warnings

import numpy as np
from PIL import Image, ImageOps

MAX_BYTES = 25 * 2**20
MAX_PIXELS = 64_000_000  # a 50-megapixel phone photo fits; a decompression bomb does not
MAX_SIDE = 3600          # sharper than this no longer helps reading, and costs memory


class UnreadablePhoto(ValueError):
    """The photo cannot be used. The message never says anything about its contents."""


def load(data: bytes, page: int = 1) -> np.ndarray:
    """JPEG bytes to an upright RGB array, turned the way a browser shows it."""
    if len(data) > MAX_BYTES:
        raise UnreadablePhoto(f"Page {page}: the file is too large.")
    if not data.startswith(b"\xff\xd8\xff"):
        raise UnreadablePhoto(f"Page {page}: this is not a JPEG photo.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise Image.DecompressionBombError
                # Decodes at a half, quarter or eighth of the size where that is enough.
                image.draft("RGB", (MAX_SIDE, MAX_SIDE))
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                return np.asarray(image)
    except Image.DecompressionBombError:
        raise UnreadablePhoto(f"Page {page}: the photo has too many pixels.") from None
    except Exception:  # Pillow's parsers fail in many ways on damaged files
        raise UnreadablePhoto(f"Page {page}: the photo is damaged and cannot be opened.") from None
