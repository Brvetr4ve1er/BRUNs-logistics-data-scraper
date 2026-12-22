"""Phone enrolment and request signing.

Enrolment: an admin creates a one-time code (10 minutes). The phone generates a
P-256 key pair it cannot export, and trades the code for a device id.

Every later request carries:
    Authorization: Device <device id>.<unix seconds>.<base64url signature>
The signature is ECDSA/SHA-256 (raw r||s, as WebCrypto produces) over:
    METHOD \\n PATH-WITH-QUERY \\n UNIX-SECONDS \\n HEX-SHA256-OF-BODY
"""
import base64
import hashlib
import secrets
import time
from datetime import timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.db import transaction
from django.utils import timezone

from .models import AuditEntry, Device, EnrolmentCode, User

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"  # no 0/O, 1/I/L or U/V mix-ups when typed
CODE_LENGTH = 10
CODE_LIFETIME = timedelta(minutes=10)
MAX_CLOCK_SKEW = 300
LAST_SEEN_EVERY = timedelta(minutes=5)


def b64url_decode(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def _hash_code(code: str) -> str:
    cleaned = "".join(c for c in code.upper() if c in CODE_ALPHABET)
    return hashlib.sha256(cleaned.encode()).hexdigest()


def create_code(user: User, created_by: User | None = None) -> str:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    EnrolmentCode.objects.create(code_hash=_hash_code(code), user=user, created_by=created_by,
                                 expires_at=timezone.now() + CODE_LIFETIME)
    AuditEntry.record("phone.code_created", user=created_by, obj=user)
    return f"{code[:5]}-{code[5:]}"


def enrol(code: str, name: str, public_key: str) -> Device | None:
    """Trade a code for a device. None when the code is wrong, used or expired."""
    key = serialization.load_der_public_key(b64url_decode(public_key))
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 public key.")
    with transaction.atomic():
        now = timezone.now()
        # The conditional update is what makes the code single-use.
        used = EnrolmentCode.objects.filter(
            code_hash=_hash_code(code), used_at=None, expires_at__gt=now, user__is_active=True,
        ).update(used_at=now)
        if not used:
            return None
        user = EnrolmentCode.objects.select_related("user").get(code_hash=_hash_code(code)).user
        device = Device.objects.create(user=user, name=name.strip()[:80] or "Phone", public_key=public_key)
        AuditEntry.record("phone.enrolled", user=user, device=device, obj=device)
    return device


class BadSignature(Exception):
    pass


def authenticate(header: str, method: str, path: str, body: bytes) -> Device:
    scheme, _, value = header.partition(" ")
    parts = value.split(".")
    if scheme != "Device" or len(parts) != 3:
        raise BadSignature("missing")
    device_id, timestamp, signature = parts
    try:
        device = Device.objects.select_related("user").get(
            pk=device_id, revoked_at=None, user__is_active=True)
        raw = b64url_decode(signature)
        seconds = int(timestamp)
    except (Device.DoesNotExist, ValueError, ArithmeticError) as error:
        raise BadSignature("unknown") from error
    except Exception as error:  # Django raises ValidationError for a malformed UUID
        raise BadSignature("unknown") from error
    if len(raw) != 64:
        raise BadSignature("unknown")
    message = "\n".join([method.upper(), path, timestamp, hashlib.sha256(body).hexdigest()]).encode()
    der = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
    key = serialization.load_der_public_key(b64url_decode(device.public_key))
    try:
        key.verify(der, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as error:
        raise BadSignature("unknown") from error
    if abs(time.time() - seconds) > MAX_CLOCK_SKEW:
        # Only told to a phone whose signature is right, so it can fix its clock.
        raise BadSignature("clock")
    now = timezone.now()
    if device.last_seen_at is None or now - device.last_seen_at > LAST_SEEN_EVERY:
        Device.objects.filter(pk=device.pk).update(last_seen_at=now)
    return device
