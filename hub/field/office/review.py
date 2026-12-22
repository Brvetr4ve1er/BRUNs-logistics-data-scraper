"""Checking one document: its photo beside what was read from it."""
import json
import math
import time
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_safe

from field import intake, jobs, sealing
from field.fields import FIELDS, LABELS
from field.login import role_required
from field.models import AuditEntry, Capture, DocType, Document, FieldValue

from . import values
from .common import EDITABLE, current_fields, fingerprint, name_on, page

LEVELS = {
    "A": ("Proven", "The check digit fits, and two readings agree."),
    "B": ("Compare with the photo", "Two readings agree."),
    "C": ("Compare with the photo", "Read only once."),
    "D": ("Look closely", "The readings disagree or are unclear."),
}
REJECT_REASONS = ["Blurred. Take it again.", "Glare hides some of the text. Take it again.",
                  "Part of the page is cut off. Take it again.", "This is not the document it should be.",
                  "We already have this document."]
CHANGED = "Someone changed this document while you had it open, so nothing was done. Look at it again."
VIEWING_SECONDS = 10 * 60


# ─── What the page shows ─────────────────────────────────────────────────────

@dataclass
class Row:
    name: str
    label: str
    required: bool
    value: str
    state: str  # proven, done, check or missing
    badge: str
    why: str
    seen: str
    direction: str
    page: int | None
    box: str
    error: str = ""


def field_fingerprint(field: FieldValue | None) -> str:
    return fingerprint(*(field.value, field.read_value, field.level, field.confirmed_at, field.confirmed_by_id)
                       if field else ())


def document_fingerprint(document: Document, fields: dict[str, FieldValue]) -> str:
    return fingerprint(document.doc_type, document.status, document.note, document.person_id, document.page_count,
                       [(name, field_fingerprint(field)) for name, field in sorted(fields.items())])


def _box(raw) -> str:
    """The reader's rectangle, or nothing if it is not one."""
    if isinstance(raw, list) and len(raw) == 4 and all(isinstance(n, int | float) and math.isfinite(n) for n in raw):
        x0, y0, x1, y1 = (min(max(float(n), 0), 1) for n in raw)
        if x0 < x1 and y0 < y1:
            return json.dumps([x0, y0, x1, y1])
    return ""


def _row(name: str, required: bool, field: FieldValue | None) -> Row:
    field = field or FieldValue(name=name, level="D" if required else "C")
    note = field.note.strip()
    if field.confirmed_at:
        who = field.confirmed_by.get_username() if field.confirmed_by else "someone"
        state, badge = "done", f"Checked by {who}"
        why = timezone.localtime(field.confirmed_at).strftime("%d/%m/%Y %H:%M")
        if field.value != field.read_value:
            why += f". The machine read: {values.show(name, field.read_value) or 'nothing'}"
    elif field.value and not field.needs_check:
        state, (badge, why) = "proven", LEVELS["A"]
    elif field.value:
        state, (badge, why) = "check", LEVELS[field.level]
        why = note or why
    elif required:
        state, badge, why = "missing", "Type it in", note or "Not found on the photo."
    else:
        state, badge = "check", "Type it in, or leave it empty"
        why = note or "Not found on the photo."
    direction = "rtl" if name in values.ARABIC_FIELDS else "auto" if name in values.EITHER_SCRIPT else "ltr"
    return Row(name, LABELS[name], required, values.show(name, field.value), state, badge, why,
               field_fingerprint(field if field.pk else None), direction, field.source_page, _box(field.source_box))


def _render(request, document: Document, *, focus: str = "", error: str = "", typed: str | None = None, status: int = 200):
    fields = current_fields(document)
    rows = [_row(name, required, fields.get(name)) for name, required in FIELDS[document.doc_type].items()]
    open_rows = [r.name for r in rows if r.state in ("check", "missing")]
    for row in rows:
        if error and row.name == focus:
            row.error = error
            row.value = row.value if typed is None else typed
    editable = document.status in EDITABLE
    blocking = values.blocking(document.doc_type, fields)
    pages = [{"number": number, "capture": c.pk, "missing": not sealing.capture_path(c.pk).exists()}
             for number, c in enumerate(document.pages.all(), 1)]
    context = {
        "document": document, "rows": rows, "editable": editable, "pages": pages,
        "photo_pass": photo_pass(request.user, document.pk), "seen": document_fingerprint(document, fields),
        "focus": focus or (open_rows[0] if open_rows else ""), "left": len(open_rows),
        "blocked": bool(blocking), "problems": [(LABELS[n], reason) for n, reason in blocking.items() if n not in open_rows],
        "decided": document.status in (Document.Status.APPROVED, Document.Status.REJECTED),
        "name": name_on({n: f.value for n, f in fields.items()}), "types": DocType.choices,
        "reject_reasons": REJECT_REASONS, "others": _others_viewing(document, request.user),
        "expiry": values.expiry_note(fields["expiry_date"].value) if "expiry_date" in fields else "",
        "queue": Document.objects.filter(status__in=EDITABLE).count(), "section": "inbox", "Status": Document.Status,
    }
    template = "_panel" if request.headers.get("X-Partial") else "document"
    return page(request, template, context, status)


def load(pk) -> Document:
    found = Document.objects.select_related("person", "case", "captured_by", "reviewed_by")
    return get_object_or_404(found.prefetch_related("fields__confirmed_by", "pages"), pk=pk)


@role_required("can_review")
@require_GET
def document(request, pk):
    found = load(pk)
    AuditEntry.record("document.viewed", user=request.user, obj=found)
    _mark_viewing(found, request.user)
    return _render(request, found, focus=request.GET.get("focus", ""))


# ─── Who else is looking ─────────────────────────────────────────────────────

def viewers(document_id) -> dict[str, float]:
    # Memory is enough: one web process, and losing this only loses a courtesy.
    return {who: at for who, at in cache.get(f"viewing:{document_id}", {}).items() if time.time() - at < VIEWING_SECONDS}


def _mark_viewing(document: Document, user) -> None:
    cache.set(f"viewing:{document.pk}", {**viewers(document.pk), user.get_username(): time.time()}, VIEWING_SECONDS)


def _others_viewing(document: Document, user) -> list[str]:
    return [who for who in viewers(document.pk) if who != user.get_username()]


@role_required("can_review")
@require_GET
def next_document(request):
    """The oldest document to check that no colleague has open, starting after the one just seen."""
    queue = list(Document.objects.filter(status__in=EDITABLE).order_by("created_at", "pk").values_list("created_at", "pk"))
    try:
        seen = Document.objects.filter(pk=request.GET.get("after")).values_list("created_at", "pk").first()
    except ValidationError:
        seen = None
    if seen:
        queue = [row for row in queue if row > seen] + [row for row in queue if row < seen]
    for _, pk in queue:
        if all(who == request.user.get_username() for who in viewers(pk)):
            return redirect("office:document", pk)
    messages.info(request, "Nothing else is waiting for you to check.")
    return redirect("office:inbox")


# ─── Saving one field ────────────────────────────────────────────────────────

@role_required("can_review")
@require_POST
def field(request, pk, name):
    typed = values.tidy(request.POST.get("value", ""))
    with transaction.atomic():  # holds the write lock, so what is checked here cannot change before it is saved
        found = load(pk)
        if name not in FIELDS[found.doc_type]:
            raise Http404
        error, status = _save_field(found, name, typed, request)
    found = load(pk)
    if error:
        return _render(request, found, focus=name, error=error, typed=typed if status == 422 else None, status=status)
    if request.headers.get("X-Partial"):
        return _render(request, found)
    order = list(FIELDS[found.doc_type])
    order = order[order.index(name) + 1:] + order[:order.index(name)]
    fields = current_fields(found)
    following = next((n for n in order if n not in fields or fields[n].needs_check), None)
    return redirect(reverse("office:document", args=[pk]) + (f"?focus={following}#f-{following}" if following else "#decision"))


def _save_field(document: Document, name: str, typed: str, request) -> tuple[str, int]:
    fields = current_fields(document)
    current = fields.get(name)
    if document.status not in EDITABLE:
        return "Not saved: this document is no longer open for checking.", 409
    try:
        value, problem = values.clean(name, typed), ""
    except ValueError as error:
        value, problem = "", str(error)
    if request.POST.get("seen") != field_fingerprint(current):
        if not problem and current and current.confirmed_at and current.value == value:
            return "", 200  # a colleague confirmed the same value a moment earlier
        who = current.confirmed_by.get_username() if current and current.confirmed_by else "The machine"
        return f"Not saved: {who} changed this while you had it open. You typed: {typed or 'nothing'}", 409
    if not problem and not value and FIELDS[document.doc_type][name]:
        problem = "This is required. Read it from the photo and type it in."
    # Only compared with values that are certain, or two wrong readings could block each other's correction.
    certain = {n: f.value for n, f in fields.items() if not f.needs_check}
    if problem := problem or values.out_of_order(name, {**certain, name: value}):
        return problem, 422
    changed = value != (current.value if current else "")
    FieldValue.objects.update_or_create(document=document, name=name, defaults={
        "value": value, "confirmed_by": request.user, "confirmed_at": timezone.now()})
    if changed:
        AuditEntry.record("field.changed", user=request.user, obj=document, field=name)
    return "", 200


# ─── Deciding ────────────────────────────────────────────────────────────────

def unchanged(request, pk, *statuses) -> Document | None:
    """The document if it is still as this person saw it. Call inside a transaction."""
    found = load(pk)
    if found.status in statuses and request.POST.get("seen") == document_fingerprint(found, current_fields(found)):
        return found
    messages.error(request, CHANGED)
    return None


@role_required("can_review")
@require_POST
def change_type(request, pk):
    doc_type = request.POST.get("doc_type")
    if doc_type not in DocType.values:
        raise Http404
    with transaction.atomic():
        if found := unchanged(request, pk, *EDITABLE):
            found.doc_type = doc_type
            found.save(update_fields=["doc_type"])
            AuditEntry.record("document.type_changed", user=request.user, obj=found, to=doc_type)
            intake.start_reading(found)
            messages.success(request, "Type changed. The document is being read again.")
    return redirect("office:document", pk)


@role_required("can_review")
@require_POST
def read_again(request, pk):
    with transaction.atomic():
        if found := unchanged(request, pk, *EDITABLE, Document.Status.RECEIVING):
            if not found.pages.all():
                messages.error(request, "There is no page to read.")
                return redirect("office:document", pk)
            if found.status == Document.Status.RECEIVING:
                found.page_count = len(found.pages.all())  # carry on without the pages that never came
                found.save(update_fields=["page_count"])
            AuditEntry.record("document.read_again", user=request.user, obj=found)
            intake.start_reading(found)
            messages.success(request, "The document is being read. Checked fields keep their values.")
    return redirect("office:document", pk)


@role_required("can_review")
@require_POST
def reject(request, pk):
    reason = values.tidy(request.POST.get("reason", ""))[:300]
    if not reason:
        messages.error(request, "Say why, so the person with the phone knows what to do.")
        return redirect("office:document", pk)
    with transaction.atomic():
        found = unchanged(request, pk, *EDITABLE, Document.Status.RECEIVING)
        if found is None:
            return redirect("office:document", pk)
        found.status, found.note = Document.Status.REJECTED, reason
        found.reviewed_by, found.reviewed_at = request.user, timezone.now()
        found.save(update_fields=["status", "note", "reviewed_by", "reviewed_at"])
        AuditEntry.record("document.rejected", user=request.user, obj=found)
    messages.success(request, "Document rejected. The reason is shown on the phone.")
    return redirect(reverse("office:next") + f"?after={pk}")


@role_required("can_review")
@require_POST
def reopen(request, pk):
    with transaction.atomic():
        if found := unchanged(request, pk, Document.Status.APPROVED, Document.Status.REJECTED):
            was_approved = found.status == Document.Status.APPROVED
            found.status, found.note = Document.Status.REVIEW, ""
            found.reviewed_by = found.reviewed_at = None
            found.save(update_fields=["status", "note", "reviewed_by", "reviewed_at"])
            AuditEntry.record("document.reopened", user=request.user, obj=found)
            messages.success(request, "Open again. It does not count for the family until it is approved again."
                             if was_approved else "Open again for checking.")
    return redirect("office:document", pk)


# ─── Photos ──────────────────────────────────────────────────────────────────

def photo_pass(user, owner_id) -> str:
    """Put in photo links by a page that has already logged the viewing."""
    return signing.dumps([user.pk, str(owner_id)], salt="photo", compress=False)


def _has_pass(request, owner_id) -> bool:
    try:
        allowed = signing.loads(request.GET.get("pass", ""), salt="photo", max_age=settings.SESSION_MAX_SECONDS)
    except signing.BadSignature:
        return False
    return allowed == [request.user.pk, str(owner_id)]


@role_required("can_review")
@require_safe
def photo(request, pk):
    """Opens the sealed photo in memory. The picture is never written to disk."""
    capture = get_object_or_404(Capture.objects.select_related("document"), pk=pk)
    owner = capture.document or capture
    if not _has_pass(request, owner.pk):
        AuditEntry.record("document.viewed", user=request.user, obj=owner)
    try:
        _, jpeg = sealing.open_capture(capture.pk)
    except (OSError, sealing.SealError):
        response = HttpResponse("This photo is missing or cannot be opened.", content_type="text/plain", status=404)
    else:
        response = HttpResponse(jpeg, content_type="image/jpeg")
    response["Cache-Control"] = "no-store"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@role_required("can_review")
def unfiled(request, pk):
    """A photo that belongs to no document: say why, show it if it opens, and let a person place it."""
    capture = get_object_or_404(Capture.objects.select_related("device__user"), pk=pk)
    if capture.document_id:
        return redirect("office:document", capture.document_id)
    opens, details = _inspect(capture)
    if request.method == "POST":
        if opens and request.POST.get("doc_type") in DocType.values:
            return _file(request, capture, details, request.POST["doc_type"])
        Capture.objects.filter(pk=pk, document=None).update(error="")
        jobs.enqueue("open", f"open:{pk}", {"capture": str(pk)}, again=True)
        AuditEntry.record("capture.retried", user=request.user, obj=capture)
        messages.success(request, "The hub will try to open this photo again.")
        return redirect("office:inbox")
    AuditEntry.record("document.viewed", user=request.user, obj=capture)
    return page(request, "unfiled", {
        "capture": capture, "opens": opens, "details": details, "types": DocType.choices, "section": "inbox",
        "photo_pass": photo_pass(request.user, capture.pk)})


def _inspect(capture: Capture) -> tuple[bool, intake.CaptureMetadata | None]:
    try:
        raw, _ = sealing.open_capture(capture.pk)
    except (OSError, sealing.SealError):
        return False, None
    try:
        return True, intake.CaptureMetadata.model_validate(raw)
    except ValueError:
        return True, None


def _file(request, capture: Capture, details, doc_type: str):
    """Start a new document from a photo that could not be filed by itself."""
    user = capture.device.user if capture.device else None
    with transaction.atomic():
        document = Document.objects.create(
            pk=uuid.uuid7(), doc_type=doc_type, captured_by=user, case_note=details.case_note.strip() if details else "",
            captured_at=details.captured_at if details else None)
        if not Capture.objects.filter(pk=capture.pk, document=None).update(document=document, page=1, error=""):
            transaction.set_rollback(True)
            messages.error(request, CHANGED)
            return redirect("office:inbox")
        AuditEntry.record("capture.filed", user=request.user, obj=capture, document=str(document.pk))
        intake.start_reading(document)
    messages.success(request, "Filed as a new document. It is being read now.")
    return redirect("office:document", document.pk)
