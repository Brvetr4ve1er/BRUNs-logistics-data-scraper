"""What phones talk to. Everything except enrolment needs a signed request."""
import hashlib
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.security.base import AuthBase

from . import devices, intake, sealing
from .models import Capture, Device
from .throttle import Throttle

enrol_attempts = Throttle("enrol", limit=20, window=600)


class SignedByDevice(AuthBase):
    openapi_type = "http"
    openapi_scheme = "device"

    def __call__(self, request: HttpRequest) -> Device | None:
        if int(request.headers.get("Content-Length") or 0) > settings.MAX_CAPTURE_BYTES:
            raise HttpError(413, "Too large.")
        try:
            return devices.authenticate(request.headers.get("Authorization", ""), request.method,
                                        request.get_full_path(), request.body)
        except devices.BadSignature as error:
            if str(error) == "clock":
                raise HttpError(401, f"clock:{int(timezone.now().timestamp())}") from error
            return None


api = NinjaAPI(title="Field hub", version="1", auth=SignedByDevice(), docs_url=None, openapi_url=None)


class EnrolIn(Schema):
    code: str
    name: str
    public_key: str


class HubKeyOut(Schema):
    hub_key: str
    key_id: str
    now: int


class EnrolOut(HubKeyOut):
    device_id: UUID
    user: str


class ReceiptOut(Schema):
    id: UUID
    sha256: str
    received_at: datetime


class CaptureStatusOut(Schema):
    id: UUID
    received_at: datetime
    error: str
    document_id: UUID | None
    document_status: str
    document_note: str


def _hub_key() -> dict:
    return {"hub_key": sealing.public_key(), "key_id": sealing.key_id(), "now": int(timezone.now().timestamp())}


@api.post("enrol", auth=None, response=EnrolOut)
def enrol(request, data: EnrolIn):
    if not enrol_attempts.allowed("all"):
        raise HttpError(429, "Too many attempts. Wait ten minutes.")
    try:
        device = devices.enrol(data.code, data.name, data.public_key)
    except ValueError as error:
        raise HttpError(400, "The phone sent an unusable key.") from error
    if device is None:
        enrol_attempts.hit("all")
        raise HttpError(400, "That code is wrong, already used or expired.")
    return {"device_id": device.pk, "user": device.user.get_username(), **_hub_key()}


@api.get("hub", response=HubKeyOut)
def hub(request):
    return _hub_key()


@api.put("captures/{uuid:capture_id}", response={200: ReceiptOut, 201: ReceiptOut})
def put_capture(request, capture_id: UUID):
    sealed = request.body
    if hashlib.sha256(sealed).hexdigest() != request.headers.get("X-Content-SHA256", "").lower():
        raise HttpError(400, "The upload arrived damaged. Send it again.")
    if not sealed.startswith(b"age-encryption.org/v1\n"):
        raise HttpError(400, "Only sealed photos are accepted.")
    if request.headers.get("X-Key-Id") != sealing.key_id():
        raise HttpError(409, "key-changed")
    try:
        capture, created = intake.receive(request.auth, capture_id, sealed)
    except intake.Conflict as error:
        raise HttpError(409, "id-reused") from error
    return (201 if created else 200), capture


@api.get("captures", response=list[CaptureStatusOut])
def captures(request):
    """The latest uploads from this phone, so staff can see what still needs them."""
    rows = Capture.objects.filter(device=request.auth).select_related("document").order_by("-received_at")[:100]
    return [{"id": c.pk, "received_at": c.received_at, "error": c.error, "document_id": c.document_id,
             "document_status": c.document.status if c.document else "",
             "document_note": c.document.note if c.document else ""} for c in rows]
