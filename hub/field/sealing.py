"""Sealed captures.

A phone encrypts every photo to the hub's public key (age, X25519) before it
stores it, so a lost phone or an intercepted upload holds nothing readable.
The hub keeps the sealed file as it arrived and opens it in memory when needed.

Sealed contents:  4-byte big-endian length | JSON metadata | JPEG bytes
"""
import hashlib
import json
import os
import struct
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import pyrage
from django.conf import settings

MAX_METADATA_BYTES = 64 * 1024


class SealError(ValueError):
    """The file cannot be opened or is not in the expected form."""


# ─── Hub key ─────────────────────────────────────────────────────────────────

def _key_path() -> Path:
    return settings.DATA_DIR / "hub-key"


def create_key() -> str:
    """Create the hub's key pair. Returns the secret so it can be backed up on paper."""
    secret = str(pyrage.x25519.Identity.generate())
    import_key(secret)
    return secret


def has_key() -> bool:
    return _key_path().exists()


def import_key(secret: str) -> None:
    """Install a key, for example the one kept on paper. Never replaces an existing one."""
    if has_key():
        raise SealError(f"A hub key already exists at {_key_path()}. Replacing it would lose every sealed photo.")
    _write_atomic(_key_path(), _protect(secret.encode()))
    _identity.cache_clear()


@lru_cache(maxsize=1)
def _identity() -> pyrage.x25519.Identity:
    try:
        raw = _key_path().read_bytes()
    except FileNotFoundError:
        raise SealError("The hub has no key yet. Run: manage.py setup_hub") from None
    return pyrage.x25519.Identity.from_str(_unprotect(raw).decode())


def public_key() -> str:
    return str(_identity().to_public())


def key_id() -> str:
    return hashlib.sha256(public_key().encode()).hexdigest()[:16]


def _protect(data: bytes) -> bytes:
    """On Windows, tie the key to this PC (DPAPI), so a copied file is useless elsewhere.

    Not to one account: setup runs as administrator and the services under their
    own accounts. On the PC itself, folder permissions decide who may read it.
    """
    return _dpapi("CryptProtectData", data) if sys.platform == "win32" else data


def _unprotect(data: bytes) -> bytes:
    return _dpapi("CryptUnprotectData", data) if sys.platform == "win32" else data


def _dpapi(function: str, data: bytes) -> bytes:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    source = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    CRYPTPROTECT_UI_FORBIDDEN, CRYPTPROTECT_LOCAL_MACHINE = 0x1, 0x4
    flags = CRYPTPROTECT_UI_FORBIDDEN | (CRYPTPROTECT_LOCAL_MACHINE if function == "CryptProtectData" else 0)
    if not getattr(ctypes.windll.crypt32, function)(
            ctypes.byref(source), None, None, None, None, flags, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


# ─── Sealed files ────────────────────────────────────────────────────────────

def capture_path(capture_id: UUID) -> Path:
    # The last characters of a UUIDv7 are random, so folders fill evenly.
    name = str(UUID(str(capture_id)))
    return settings.DATA_DIR / "captures" / name[-2:] / f"{name}.age"


def store(capture_id: UUID, sealed: bytes) -> None:
    """Write the file so that it either exists completely or not at all."""
    path = capture_path(capture_id)
    # No mode here: on Windows 0o700 would lock out the worker's account. The data folder is private already.
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, sealed)


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")  # created 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    if os.name == "posix":  # make the rename itself durable
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def seal(metadata: dict, jpeg: bytes, recipient: str | None = None) -> bytes:
    """What the phone does. Used by office uploads and tests."""
    header = json.dumps(metadata, ensure_ascii=False).encode()
    to = pyrage.x25519.Recipient.from_str(recipient or public_key())
    return pyrage.encrypt(struct.pack(">I", len(header)) + header + jpeg, [to])


def open_sealed(sealed: bytes) -> tuple[dict, bytes]:
    """Return (metadata, jpeg)."""
    try:
        plain = pyrage.decrypt(sealed, [_identity()])
    except pyrage.DecryptError as error:
        raise SealError("Not sealed to this hub's key, or damaged.") from error
    if len(plain) < 4:
        raise SealError("Truncated.")
    (length,) = struct.unpack_from(">I", plain)
    if length > MAX_METADATA_BYTES or 4 + length > len(plain):
        raise SealError("Bad metadata length.")
    try:
        metadata = json.loads(plain[4:4 + length])
    except ValueError as error:
        raise SealError("Metadata is not JSON.") from error
    jpeg = plain[4 + length:]
    if not isinstance(metadata, dict) or not jpeg.startswith(b"\xff\xd8\xff"):
        raise SealError("Not a JPEG photo.")
    return metadata, jpeg


def open_capture(capture_id: UUID) -> tuple[dict, bytes]:
    return open_sealed(capture_path(capture_id).read_bytes())
