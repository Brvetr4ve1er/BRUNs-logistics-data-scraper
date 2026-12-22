"""Printed Arabic, read by an optional llama.cpp server on this same computer.

Arabic values are level C at best. Nothing is ever turned from Arabic into Latin letters or back.
"""
import base64
import http.client
import io
import ipaddress
import json
import re
import time
import unicodedata
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

from . import Reading

BUDGET = 480          # seconds for all pages together; the whole reader gets 900
SIDE = 1600
LONGEST_ANSWER = 2**20
NAMES = {"surname_ar": ("اللقب", "لقب"), "given_names_ar": ("الاسم", "الأسماء", "الاسماء", "الإسم")}
PROMPT = "OCR:"       # what PaddleOCR-VL was trained to answer with plain text


class NotLocal(ValueError):
    pass


def address(url: str) -> tuple[str, int, str]:
    """(host, port, path) of a server on this computer. Documents must never go anywhere else."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if parts.scheme != "http" or not local or parts.username:
        raise NotLocal("The Arabic reader must run on this computer (http://127.0.0.1:PORT).")
    # Connect by number: a changed hosts file could send "localhost" elsewhere.
    return "127.0.0.1" if host == "localhost" else host, parts.port or 80, parts.path.rstrip("/")


def _transcribe(rgb: np.ndarray, url: str, timeout: float) -> str:
    """The text of one page. http.client follows no redirects and uses no proxy, which is the point."""
    host, port, path = address(url)
    image = Image.fromarray(rgb)
    image.thumbnail((SIDE, SIDE), Image.Resampling.LANCZOS)
    jpeg = io.BytesIO()
    image.save(jpeg, "JPEG", quality=92)
    picture = "data:image/jpeg;base64," + base64.b64encode(jpeg.getvalue()).decode()
    body = json.dumps({"temperature": 0, "max_tokens": 2048, "stream": False, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": picture}}, {"type": "text", "text": PROMPT}]}]})
    path = (path.removesuffix("/v1") + "/v1/chat/completions")
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request("POST", path, body, {"Content-Type": "application/json"})
        response = connection.getresponse()
        answer = response.read(LONGEST_ANSWER)
        if response.status != 200:
            raise ValueError("The Arabic reader answered with an error.")
        return str(json.loads(answer)["choices"][0]["message"]["content"])
    finally:
        connection.close()


def _plain(text: str) -> str:
    """Without vowel marks and stretching, and with one form of alef."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub("[أإآٱ]", "ا", text.replace("ـ", ""))


_LETTERS = re.compile(r"[\u0621-\u064A\u066E-\u06D3 ]{2,60}")


def find(text: str) -> dict[str, list[tuple[str, str]]]:
    """(value, line it stands on) for each Arabic name that follows its label or stands on the next line."""
    lines = [re.sub(r"[*#|>`]", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    labels = {_plain(word): name for name, words in NAMES.items() for word in words}
    either = "|".join(sorted(labels, key=len, reverse=True))
    out: dict[str, list[tuple[str, str]]] = {}
    for number, line in enumerate(lines):
        # NFC first, so that marks stay with their letters while the label is looked for without them.
        line = unicodedata.normalize("NFC", line)
        found = list(re.finditer(rf"(?:^|(?<=\s))({either})\s*(?=[:：]|$)", re.sub("[أإآٱ]", "ا", line)))
        for index, match in enumerate(found):
            stop = found[index + 1].start() if index + 1 < len(found) else len(line)
            value, source = line[match.end():stop].strip(" :："), line
            if not value and index + 1 == len(found) and number + 1 < len(lines):
                value = source = lines[number + 1]
            value = " ".join(value.split())
            if _LETTERS.fullmatch(_plain(value)) and _plain(value) not in labels:
                out.setdefault(labels[match[1]], []).append((value, source))
    return out


def read(photos: list[np.ndarray], url: str) -> dict[str, Reading]:
    """Arabic names. Whatever goes wrong, the rest of the document is still read."""
    def empty(note: str) -> dict[str, Reading]:
        return {name: Reading(name, "", "C", note=note) for name in NAMES}

    if not url:
        return empty("Arabic is not read automatically on this computer.")
    found: dict[str, list[tuple[str, str, int]]] = {}
    until = time.monotonic() + BUDGET
    try:
        for page, photo in enumerate(photos, 1):
            left = until - time.monotonic()
            if left < 5:
                return empty("Reading the Arabic text took too long.")
            for name, values in find(_transcribe(photo, url, left)).items():
                found.setdefault(name, []).extend((value, source, page) for value, source in values)
    except NotLocal as error:
        return empty(str(error))
    except Exception:  # not running, too slow, or an unexpected answer
        return empty("The Arabic reader did not answer.")
    out = empty("No Arabic name was found on the photo.")
    for name, values in found.items():
        value, source, page = values[0]
        same = len({_plain(v) for v, _, _ in values}) == 1
        note = "Read by a small local model. Compare every letter." if same else "The page shows two different values."
        out[name] = Reading(name, value, "C" if same else "D", source, page, None, note)
    return out
