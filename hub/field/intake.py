"""From sealed photo to a document waiting for review."""
import hashlib
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.db import transaction
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import jobs, sealing
from .extract.isolated import read_isolated
from .fields import FIELDS
from .models import AuditEntry, Capture, Device, DocType, Document, FieldValue


class CaptureMetadata(BaseModel):
    """What the phone seals together with each photo."""
    model_config = ConfigDict(extra="ignore")
    capture_id: UUID
    document_id: UUID
    page: int = Field(ge=1, le=30)
    page_count: int = Field(ge=1, le=30)
    doc_type: DocType
    case_note: str = Field("", max_length=120)
    captured_at: datetime | None = None


class Conflict(Exception):
    """The same capture id was already used for different contents."""


def receive(device: Device, capture_id: UUID, sealed: bytes) -> tuple[Capture, bool]:
    """Store an upload. Safe to repeat: the phone retries until it hears back."""
    digest = hashlib.sha256(sealed).hexdigest()
    # The transaction takes the write lock at once, so two uploads with the same
    # id queue up here and the second can never overwrite the first one's file.
    with transaction.atomic():
        existing = Capture.objects.filter(pk=capture_id).first()
        if existing is None:
            capture = Capture.objects.create(pk=capture_id, device=device, sha256=digest, size=len(sealed))
            jobs.enqueue("open", f"open:{capture_id}", {"capture": str(capture_id)})
            AuditEntry.record("capture.received", user=device.user, device=device, obj=capture)
            sealing.store(capture_id, sealed)  # on disk before the commit, and so before we reply
            return capture, True
    # Whoever sends the same bytes already has the photo, so they may have the
    # receipt: a phone that was registered again would otherwise never get it.
    if existing.sha256 != digest:
        raise Conflict
    return existing, False


def _open_failed(payload: dict, error: str) -> None:
    Capture.objects.filter(pk=payload["capture"]).update(error="This photo could not be opened.")


@jobs.handler("open", on_give_up=_open_failed)
def open_capture(payload: dict) -> None:
    """Unseal one photo and file it under its document."""
    capture = Capture.objects.select_related("device__user").get(pk=payload["capture"])
    if capture.document_id:
        return
    sealed = sealing.capture_path(capture.pk).read_bytes()
    if hashlib.sha256(sealed).hexdigest() != capture.sha256:
        raise sealing.SealError("The stored file does not match its hash.")
    try:
        raw, _ = sealing.open_sealed(sealed)
        meta = CaptureMetadata.model_validate(raw)
        if meta.capture_id != capture.pk or meta.page > meta.page_count:
            raise sealing.SealError("The sealed details do not belong to this upload.")
    except (sealing.SealError, ValidationError) as error:
        # Trying again cannot help. Keep the file and show the problem.
        reason = str(error) if isinstance(error, sealing.SealError) else "The sealed details are not valid."
        Capture.objects.filter(pk=capture.pk).update(error=reason)
        AuditEntry.record("capture.unreadable", device=capture.device, obj=capture)
        return
    user = capture.device.user if capture.device else None
    with transaction.atomic():
        document, _ = Document.objects.get_or_create(pk=meta.document_id, defaults={
            "doc_type": meta.doc_type, "case_note": meta.case_note.strip(), "page_count": meta.page_count,
            "captured_by": user, "captured_at": meta.captured_at})
        if document.captured_by_id != (user.pk if user else None):
            problem = "This photo names a document that someone else started."
        elif document.pages.filter(page=meta.page).exists():
            problem = f"Page {meta.page} was already received."
        elif document.status in (Document.Status.APPROVED, Document.Status.REJECTED):
            problem = "This page arrived after its document was already decided."
        else:
            problem = ""
        if problem:
            Capture.objects.filter(pk=capture.pk).update(error=problem)
            return
        Capture.objects.filter(pk=capture.pk).update(document=document, page=meta.page)
        if document.pages.count() >= document.page_count:
            start_reading(document)


def start_reading(document: Document) -> None:
    """Queue (or repeat) the reading of a document that nobody has decided on yet."""
    changed = Document.objects.filter(pk=document.pk).exclude(
        status__in=[Document.Status.APPROVED, Document.Status.REJECTED]).update(status=Document.Status.READING)
    if changed:
        jobs.enqueue("read", f"read:{document.pk}", {"document": str(document.pk)}, again=True)


def _read_failed(payload: dict, error: str) -> None:
    """A person can still type everything in from the photo."""
    document = Document.objects.get(pk=payload["document"])
    _save_fields(document, {})
    Document.objects.filter(pk=document.pk, status=Document.Status.READING).update(
        status=Document.Status.ATTENTION, note="The photo could not be read automatically. Type the fields in.")


@jobs.handler("read", on_give_up=_read_failed)
def read(payload: dict) -> None:
    document = Document.objects.get(pk=payload["document"])
    if document.status != Document.Status.READING:
        return
    # Slow work happens outside any transaction, so uploads are never blocked.
    pages = [sealing.open_capture(c.pk)[1] for c in document.pages.order_by("page")]
    reading = read_isolated(pages, document.doc_type, settings.LLAMA_URL)
    with transaction.atomic():
        if Document.objects.filter(pk=document.pk, status=Document.Status.READING).update(
                status=Document.Status.REVIEW, note=""):
            # The type stays what a person chose, on the phone or in the office.
            _save_fields(document, {f.name: f for f in reading.fields})
            AuditEntry.record("document.read", obj=document)


def _save_fields(document: Document, readings: dict) -> None:
    """Store readings for every field the type has, without undoing a person's work."""
    confirmed = set(document.fields.filter(confirmed_at__isnull=False).values_list("name", flat=True))
    document.fields.filter(confirmed_at=None).delete()
    rows = []
    for name, required in FIELDS[document.doc_type].items():
        if name in confirmed:
            continue
        found = readings.get(name)
        if found and found.value:
            rows.append(FieldValue(
                document=document, name=name, value=found.value[:300], read_value=found.value[:300],
                level=found.level if found.level in FieldValue.Level.values else FieldValue.Level.D,
                source_text=found.source_text[:500], source_page=found.page, source_box=found.box,
                note=found.note[:300]))
        else:
            rows.append(FieldValue(
                document=document, name=name, level=FieldValue.Level.D if required else FieldValue.Level.C,
                note=(found.note if found and found.note else "Not found on the photo.")[:300]))
    FieldValue.objects.bulk_create(rows)
