"""From sealed photo to review, including crashes and hostile input."""
import subprocess
import sys
import uuid
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from field import intake, jobs, sealing
from field.extract import DocumentReading, Reading, isolated
from field.models import AuditEntry, Capture, Document, FieldValue, Job


@pytest.fixture
def reader(monkeypatch):
    """Stand in for OCR with a fixed answer."""
    answer = DocumentReading("PASSPORT", [
        Reading("surname", "BENALI", "B", "BENALI", 1), Reading("document_number", "123456789", "A")])
    monkeypatch.setattr(intake, "read_isolated", lambda *a, **k: answer)
    return answer


def drain():
    while jobs.run_one():
        pass


def test_photo_becomes_a_document_to_review(phone, jpeg, reader):
    phone.put(*phone.seal(jpeg))
    drain()
    document = Document.objects.get()
    assert (document.status, document.case_note, document.captured_by) == ("review", "Benali", phone.user)
    fields = {f.name: f for f in document.fields.all()}
    assert fields["surname"].value == "BENALI" and fields["surname"].needs_check
    assert not fields["document_number"].needs_check
    assert (fields["dob"].value, fields["dob"].level) == ("", "D"), "a missing required field must be typed in"


def test_document_waits_for_all_its_pages(phone, jpeg, reader):
    doc = str(uuid.uuid7())
    phone.put(*phone.seal(jpeg, document_id=doc, page=2, page_count=2, doc_type="BIRTH_CERTIFICATE"))
    drain()
    assert Document.objects.get().status == "receiving"
    phone.put(*phone.seal(jpeg, document_id=doc, page=1, page_count=2, doc_type="BIRTH_CERTIFICATE"))
    drain()
    assert Document.objects.get().status == "review"


def test_a_page_that_comes_after_the_decision_is_not_slipped_in(phone, jpeg, reader):
    doc = str(uuid.uuid7())
    phone.put(*phone.seal(jpeg, document_id=doc))
    drain()
    Document.objects.update(status="approved")
    phone.put(*phone.seal(jpeg, document_id=doc, page=2, page_count=2))
    drain()
    assert Document.objects.get().pages.count() == 1
    assert "already decided" in Capture.objects.get(document=None).error


def test_reading_never_changes_the_type_a_person_chose(phone, jpeg, reader):
    phone.put(*phone.seal(jpeg, doc_type="ID_CARD"))
    drain()  # the reader claims it is a passport
    assert Document.objects.get().doc_type == "ID_CARD"


def test_mismatched_details_are_kept_but_not_filed(phone, jpeg):
    """A sealed photo cannot be passed off under another upload's id."""
    _, sealed = phone.seal(jpeg)
    phone.put(uuid.uuid7(), sealed)
    drain()
    capture = Capture.objects.get()
    assert capture.document is None and capture.error
    assert Job.objects.get().state == "done", "retrying cannot fix this"


def test_a_worker_killed_mid_job_loses_nothing(phone, jpeg, reader):
    phone.put(*phone.seal(jpeg))
    job = jobs.claim()  # ...and then the worker dies
    assert jobs.claim() is None, "still leased"
    Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
    drain()
    assert Document.objects.get().status == "review"
    assert Job.objects.get(pk=job.pk).attempts == 2


def test_new_photos_are_filed_before_older_ones_are_read(phone, jpeg, reader):
    phone.put(*phone.seal(jpeg))
    jobs.run_one()
    phone.put(*phone.seal(jpeg))
    jobs.run_one()
    assert [d.status for d in Document.objects.all()] == ["reading", "reading"]


def test_a_file_that_always_fails_is_set_aside(phone, jpeg, monkeypatch):
    def broken(*a, **k):
        raise isolated.ReadError("nope")
    monkeypatch.setattr(intake, "read_isolated", broken)
    phone.put(*phone.seal(jpeg))
    for _ in range(6):
        drain()
        Job.objects.update(run_after=timezone.now())
    document = Document.objects.get()
    assert document.status == "attention"
    assert document.fields.count() == 10, "a person can still type the fields in"
    assert Job.objects.get(kind="read").state == "failed"


def test_reading_again_keeps_what_a_person_confirmed(phone, jpeg, reader):
    phone.put(*phone.seal(jpeg))
    drain()
    document = Document.objects.get()
    document.fields.filter(name="surname").update(value="BEN ALI", confirmed_at=timezone.now())
    intake.start_reading(document)
    drain()
    assert document.fields.get(name="surname").value == "BEN ALI"
    Document.objects.update(status="approved")
    intake.start_reading(document)
    assert Document.objects.get().status == "approved"


def test_reader_runs_isolated_without_hub_settings(jpeg, monkeypatch):
    seen = {}
    real = subprocess.run

    def spy(*args, **kwargs):
        seen.update(kwargs["env"])
        return real(*args, **kwargs)
    monkeypatch.setattr(isolated.subprocess, "run", spy)
    monkeypatch.setenv("HUB_SECRET", "x")
    assert isolated.read_isolated([jpeg], "OTHER").doc_type == "OTHER"
    assert not [k for k in seen if k.startswith(("HUB_", "DJANGO"))]


def test_reader_that_hangs_or_crashes_is_reported(jpeg, monkeypatch):
    with pytest.raises(isolated.ReadError):
        isolated.read_isolated([jpeg], "OTHER", timeout=0.01)
    monkeypatch.setattr(sys, "executable", "/bin/false")
    with pytest.raises(isolated.ReadError):
        isolated.read_isolated([jpeg], "OTHER")


# ─── Sealing ──────────────────────────────────────────────────────────────────

def test_only_this_hub_can_open_a_photo(jpeg):
    import pyrage
    stranger = str(pyrage.x25519.Identity.generate().to_public())
    with pytest.raises(sealing.SealError):
        sealing.open_sealed(sealing.seal({}, jpeg, stranger))
    assert sealing.open_sealed(sealing.seal({"a": "é"}, jpeg)) == ({"a": "é"}, jpeg)


@pytest.mark.parametrize("plain", [b"", b"\x00", b"\xff\xff\xff\xff{}", b"\x00\x00\x00\x02{}%PDF", b"\x00\x00\x00\x02[]\xff\xd8\xff"])
def test_malformed_contents_are_refused(plain):
    import pyrage
    sealed = pyrage.encrypt(plain, [pyrage.x25519.Recipient.from_str(sealing.public_key())])
    with pytest.raises(sealing.SealError):
        sealing.open_sealed(sealed)


def test_hub_key_is_never_replaced():
    with pytest.raises(sealing.SealError):
        sealing.create_key()


# ─── Audit log ────────────────────────────────────────────────────────────────

def test_audit_entries_cannot_be_changed(make_user):
    user = make_user()
    AuditEntry.record("login", user=user)
    AuditEntry.record("export", user=user, rows=3)
    assert AuditEntry.first_broken() is None
    for sql in ("UPDATE field_auditentry SET actor='x'", "DELETE FROM field_auditentry"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_tampering_behind_the_triggers_shows(make_user):
    first = AuditEntry.record("login", user=make_user())
    AuditEntry.record("export")
    with connection.cursor() as cursor:
        cursor.execute("DROP TRIGGER audit_no_update")
        cursor.execute("UPDATE field_auditentry SET actor='someone else' WHERE id=%s", [first.pk])
    assert AuditEntry.first_broken() == first.pk


def test_a_key_is_never_replaced():
    before = sealing.key_id()
    with pytest.raises(sealing.SealError, match="already exists"):
        sealing.import_key("AGE-SECRET-KEY-1ANOTHER")
    assert sealing.key_id() == before


def test_a_crashing_reader_does_not_leak_what_it_printed(monkeypatch):
    crash = subprocess.CompletedProcess([], -11, stdout=b"", stderr=b"BENALI Amina 123456789")
    monkeypatch.setattr(isolated.subprocess, "run", lambda *_, **__: crash)
    with pytest.raises(isolated.ReadError) as error:
        isolated.read_isolated([b""], "PASSPORT")
    assert "exit code -11" in str(error.value) and "BENALI" not in str(error.value)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_ties_the_key_to_this_pc():
    assert sealing._unprotect(sealing._protect(b"secret")) == b"secret"
