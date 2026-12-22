"""The hub's data. See docs/adr/0001-field-architecture.md for the flow."""
import hashlib
import json
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.utils import timezone

from core.normalization import name_normalize


class User(AbstractUser):
    class Role(models.TextChoices):
        FIELD = "field", "Field (captures with a phone)"
        REVIEWER = "reviewer", "Reviewer (checks documents)"
        ADMIN = "admin", "Admin (people, phones, exports, deletion)"

    role = models.CharField(max_length=10, choices=Role, default=Role.FIELD)

    def save(self, *args, **kwargs):
        # The role is the only switch; Django's own flags follow it.
        if self._state.adding and self.is_superuser:  # made with createsuperuser
            self.role = self.Role.ADMIN
        self.is_staff = self.is_superuser = self.role == self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def can_review(self) -> bool:
        return self.is_active and self.role in (self.Role.REVIEWER, self.Role.ADMIN)

    @property
    def is_hub_admin(self) -> bool:
        return self.is_active and self.role == self.Role.ADMIN


class EnrolmentCode(models.Model):
    """One-time code that turns a phone into a trusted device. Only its hash is kept."""
    code_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class Device(models.Model):
    """A phone. It proves itself by signing each request with a key it never reveals."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="devices")
    name = models.CharField(max_length=80)
    public_key = models.TextField(help_text="P-256 public key, base64url SPKI")
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class Case(models.Model):
    """A family's file."""
    class Status(models.TextChoices):
        COLLECTING = "collecting", "Collecting documents"
        READY = "ready", "Ready"
        SUBMITTED = "submitted", "Submitted"
        CLOSED = "closed", "Closed"

    name = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=Status, default=Status.COLLECTING)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name


class Person(models.Model):
    class Role(models.TextChoices):
        HEAD = "head", "Head of family"
        SPOUSE = "spouse", "Spouse"
        CHILD = "child", "Child"
        OTHER = "other", "Other"

    case = models.ForeignKey(Case, null=True, blank=True, on_delete=models.CASCADE, related_name="people")
    role = models.CharField(max_length=6, choices=Role, default=Role.OTHER)
    full_name = models.CharField(max_length=200, help_text="Latin spelling exactly as printed on the passport")
    full_name_ar = models.CharField(max_length=200, blank=True)
    normalized_name = models.CharField(max_length=200, editable=False, db_index=True)
    dob = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=1, blank=True)
    nationality = models.CharField(max_length=3, blank=True)

    def save(self, *args, **kwargs):
        self.normalized_name = name_normalize(self.full_name)
        if (fields := kwargs.get("update_fields")) and "full_name" in fields:
            kwargs["update_fields"] = {*fields, "normalized_name"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.full_name


class DocType(models.TextChoices):
    PASSPORT = "PASSPORT", "Passport"
    ID_CARD = "ID_CARD", "National ID card"
    BIRTH_CERTIFICATE = "BIRTH_CERTIFICATE", "Birth certificate"
    FAMILY_BOOK = "FAMILY_BOOK", "Family booklet"
    MARRIAGE_CERTIFICATE = "MARRIAGE_CERTIFICATE", "Marriage certificate"
    PROOF_OF_ADDRESS = "PROOF_OF_ADDRESS", "Proof of address"
    BANK_STATEMENT = "BANK_STATEMENT", "Bank statement"
    OTHER = "OTHER", "Other"


class Document(models.Model):
    class Status(models.TextChoices):
        RECEIVING = "receiving", "Waiting for pages"
        READING = "reading", "Being read"
        REVIEW = "review", "Needs review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        ATTENTION = "attention", "Could not be read"

    id = models.UUIDField(primary_key=True, editable=False, help_text="Chosen by the phone")
    case = models.ForeignKey(Case, null=True, blank=True, on_delete=models.CASCADE, related_name="documents")
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")
    doc_type = models.CharField(max_length=24, choices=DocType, default=DocType.OTHER)
    status = models.CharField(max_length=10, choices=Status, default=Status.RECEIVING, db_index=True)
    case_note = models.CharField(max_length=120, blank=True, help_text="Family name typed on the phone")
    page_count = models.PositiveSmallIntegerField(default=1)
    captured_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    captured_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)


class Capture(models.Model):
    """One sealed photo. The file stays sealed on disk; see field/sealing.py."""
    id = models.UUIDField(primary_key=True, editable=False, help_text="Chosen by the phone")
    document = models.ForeignKey(Document, null=True, on_delete=models.CASCADE, related_name="pages")
    page = models.PositiveSmallIntegerField(null=True)
    device = models.ForeignKey(Device, null=True, on_delete=models.SET_NULL, related_name="captures")
    sha256 = models.CharField(max_length=64, help_text="Hash of the sealed bytes")
    size = models.PositiveIntegerField()
    received_at = models.DateTimeField(auto_now_add=True)
    error = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "page"], name="one_capture_per_page")]


class FieldValue(models.Model):
    """One value read from a document, with the evidence for it."""
    class Level(models.TextChoices):
        A = "A", "Proven: check digit passes and a second reading agrees"
        B = "B", "Two independent readings agree"
        C = "C", "One reading only"
        D = "D", "Conflict, repair or handwriting"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="fields")
    name = models.CharField(max_length=40)
    value = models.CharField(max_length=300, blank=True)
    level = models.CharField(max_length=1, choices=Level, default=Level.C)
    source_text = models.CharField(max_length=500, blank=True, help_text="Text on the page this came from")
    source_page = models.PositiveSmallIntegerField(null=True, blank=True)
    source_box = models.JSONField(null=True, blank=True, help_text="[x0, y0, x1, y1] as fractions of the page")
    note = models.CharField(max_length=300, blank=True, help_text="Why it needs a look")
    read_value = models.CharField(max_length=300, blank=True, help_text="What the machine read, before any correction")
    confirmed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "name"], name="one_value_per_field")]

    @property
    def needs_check(self) -> bool:
        return self.confirmed_at is None and self.level != self.Level.A


class Job(models.Model):
    """Background work that survives a crash. See field/jobs.py."""
    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    key = models.CharField(max_length=120, unique=True, help_text="Stops the same work being queued twice")
    kind = models.CharField(max_length=40)
    payload = models.JSONField(default=dict)
    state = models.CharField(max_length=8, choices=State, default=State.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    run_after = models.DateTimeField(default=timezone.now)
    lease_until = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "run_after"])]


class AuditEntry(models.Model):
    """Append-only record of who did what. Database triggers refuse edits.

    Each entry includes the hash of the one before it, so a removed or altered
    entry breaks the chain. Never put document contents in `detail`.
    """
    at = models.DateTimeField()
    actor = models.CharField(max_length=150)
    device = models.CharField(max_length=36, blank=True)
    action = models.CharField(max_length=40, db_index=True)
    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=40, blank=True)
    detail = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)

    class Meta:
        verbose_name_plural = "audit entries"

    def compute_hash(self) -> str:
        content = [self.prev_hash, self.at.isoformat(), self.actor, self.device, self.action,
                   self.object_type, self.object_id, self.detail]
        return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @classmethod
    def record(cls, action: str, *, user=None, device=None, obj=None, **detail) -> "AuditEntry":
        with transaction.atomic():  # IMMEDIATE: no one else can append in between
            last = cls.objects.order_by("-id").values_list("hash", flat=True).first()
            entry = cls(
                at=timezone.now(), actor=user.get_username() if user else "system",
                device=str(device.pk) if device else "", action=action,
                object_type=obj._meta.model_name if obj is not None else "",
                object_id=str(obj.pk) if obj is not None else "",
                detail=detail, prev_hash=last or "0" * 64)
            entry.hash = entry.compute_hash()
            entry.save(force_insert=True)
            return entry

    @classmethod
    def first_broken(cls) -> int | None:
        """Id of the first entry that does not fit the chain, or None when intact."""
        prev = "0" * 64
        for entry in cls.objects.order_by("id").iterator():
            if entry.prev_hash != prev or entry.compute_hash() != entry.hash:
                return entry.pk
            prev = entry.hash
        return None
