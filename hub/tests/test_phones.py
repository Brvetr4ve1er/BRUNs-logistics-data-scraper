"""Enrolment, signed requests and uploads."""
import time
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from field import devices, sealing
from field.models import AuditEntry, Capture, Device, EnrolmentCode, Job

from .conftest import Phone


def test_code_works_once_and_forgives_typing(client, make_user):
    code = devices.create_code(make_user())
    assert Phone(client).enrol(f" {code.lower()} ").status_code == 200
    assert Phone(client).enrol(code).status_code == 400
    assert Device.objects.count() == 1
    assert code.replace("-", "") not in str(EnrolmentCode.objects.values())


def test_expired_code_is_refused(client, make_user):
    code = devices.create_code(make_user())
    EnrolmentCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert Phone(client).enrol(code).status_code == 400


def test_codes_cannot_be_guessed_forever(client, make_user):
    for _ in range(20):
        assert Phone(client).enrol("WRONG-CODES").status_code == 400
    assert Phone(client).enrol(devices.create_code(make_user())).status_code == 429


def test_upload_is_stored_sealed_and_acknowledged(phone, jpeg):
    capture_id, sealed = phone.seal(jpeg)
    response = phone.put(capture_id, sealed)
    assert response.status_code == 201
    capture = Capture.objects.get()
    assert response.json()["sha256"] == capture.sha256
    on_disk = sealing.capture_path(capture_id).read_bytes()
    assert on_disk == sealed and jpeg not in on_disk and b"Benali" not in on_disk
    assert Job.objects.get().kind == "open"
    assert AuditEntry.objects.filter(action="capture.received").count() == 1


def test_retry_is_harmless_but_an_id_cannot_be_reused(phone, jpeg):
    capture_id, sealed = phone.seal(jpeg)
    assert phone.put(capture_id, sealed).status_code == 201
    assert phone.put(capture_id, sealed).status_code == 200
    _, other = phone.seal(jpeg, capture_id=capture_id)
    assert phone.put(capture_id, other).status_code == 409
    assert sealing.capture_path(capture_id).read_bytes() == sealed
    assert (Capture.objects.count(), Job.objects.count()) == (1, 1)


def test_phone_registered_again_gets_the_receipt_it_missed(phone, client, jpeg):
    capture_id, sealed = phone.seal(jpeg)
    phone.put(capture_id, sealed)
    again = Phone(client)
    again.enrol(devices.create_code(phone.user))
    assert again.put(capture_id, sealed).status_code == 200


def test_damaged_unsealed_and_wrong_key_uploads_are_refused(phone, jpeg):
    capture_id, sealed = phone.seal(jpeg)
    assert phone.put(capture_id, sealed, **{"X-Content-SHA256": "0" * 64}).status_code == 400
    assert phone.put(capture_id, jpeg).status_code == 400
    assert phone.put(capture_id, sealed, **{"X-Key-Id": "old"}).status_code == 409
    assert not Capture.objects.exists()


@pytest.mark.parametrize("header", [
    "", "Device", "Device a.b.c", "Bearer x", "Device ..", f"Device {uuid.uuid4()}.1.AAAA"])
def test_unsigned_requests_get_nothing(phone, header):
    assert phone.client.get("/api/v1/captures", headers={"Authorization": header}).status_code == 401


def test_signature_covers_the_body_path_and_method(phone, jpeg):
    capture_id, sealed = phone.seal(jpeg)
    path = f"/api/v1/captures/{capture_id}"
    for signed in (phone.sign("PUT", path, b"other"), phone.sign("PUT", path + "0", sealed), phone.sign("GET", path, sealed)):
        response = phone.client.put(path, data=sealed, content_type="application/octet-stream",
                                    headers={"Authorization": signed})
        assert response.status_code == 401


def test_wrong_clock_is_explained_only_to_a_known_phone(phone):
    response = phone.get("/api/v1/captures", at=time.time() - 3600)
    assert response.status_code == 401 and response.json()["detail"].startswith("clock:")


def test_lost_phone_or_leaver_is_cut_off(phone):
    assert phone.get("/api/v1/captures").status_code == 200
    Device.objects.update(revoked_at=timezone.now())
    assert phone.get("/api/v1/captures").status_code == 401
    Device.objects.update(revoked_at=None)
    phone.user.is_active = False
    phone.user.save()
    assert phone.get("/api/v1/captures").status_code == 401


def test_phone_sees_only_its_own_uploads(phone, client, make_user, jpeg):
    phone.put(*phone.seal(jpeg))
    other = Phone(client)
    other.enrol(devices.create_code(make_user("sara")))
    assert len(phone.get("/api/v1/captures").json()) == 1
    assert other.get("/api/v1/captures").json() == []
