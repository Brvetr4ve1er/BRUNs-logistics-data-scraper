import base64
import hashlib
import io
import os
import tempfile
import time
import uuid

os.environ.setdefault("HUB_DEV", "1")
os.environ["HUB_DATA"] = tempfile.mkdtemp(prefix="hub-test-")

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from PIL import Image


@pytest.fixture(autouse=True)
def hub_key(tmp_path, settings):
    """Every test gets its own data folder and hub key."""
    from django.core.cache import cache

    from field import sealing
    settings.DATA_DIR = tmp_path
    settings.STATIC_ROOT = tmp_path
    sealing._identity.cache_clear()
    sealing.create_key()
    cache.clear()
    yield
    sealing._identity.cache_clear()


@pytest.fixture
def jpeg():
    out = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def make_user(db):
    from field.models import User

    def make(name="amine", role="field"):
        return User.objects.create_user(name, password="correct horse battery staple", role=role)
    return make


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Phone:
    """Does what the phone app does, from enrolment to signed uploads."""

    def __init__(self, client):
        self.client = client
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = b64url(self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))

    def enrol(self, code):
        response = self.client.post("/api/v1/enrol", content_type="application/json",
                                    data={"code": code, "name": "Test phone", "public_key": self.public_key})
        if response.status_code == 200:
            self.id, self.hub_key, self.key_id = (response.json()[k] for k in ("device_id", "hub_key", "key_id"))
        return response

    def sign(self, method, path, body=b"", at=None):
        at = str(int(at or time.time()))
        message = "\n".join([method, path, at, hashlib.sha256(body).hexdigest()]).encode()
        r, s = decode_dss_signature(self.key.sign(message, ec.ECDSA(hashes.SHA256())))
        return f"Device {self.id}.{at}.{b64url(r.to_bytes(32) + s.to_bytes(32))}"

    def get(self, path, **kwargs):
        return self.client.get(path, headers={"Authorization": self.sign("GET", path, **kwargs)})

    def seal(self, jpeg, capture_id=None, **metadata):
        from field import sealing
        capture_id = capture_id or uuid.uuid7()
        meta = {"capture_id": str(capture_id), "document_id": str(uuid.uuid7()), "page": 1, "page_count": 1,
                "doc_type": "PASSPORT", "case_note": "Benali", **metadata}
        return capture_id, sealing.seal(meta, jpeg, self.hub_key)

    def put(self, capture_id, sealed, **headers):
        path = f"/api/v1/captures/{capture_id}"
        return self.client.put(path, data=sealed, content_type="application/octet-stream", headers={
            "Authorization": self.sign("PUT", path, sealed),
            "X-Content-SHA256": hashlib.sha256(sealed).hexdigest(), "X-Key-Id": self.key_id, **headers})


@pytest.fixture
def phone(client, make_user):
    from field import devices
    phone = Phone(client)
    phone.user = make_user()
    assert phone.enrol(devices.create_code(phone.user)).status_code == 200
    return phone
