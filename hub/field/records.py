"""Deleting for good: sealed photos, database rows and queued work.

The photos go first, and the rows only disappear when the transaction commits
after the last photo is gone. So after a crash or a locked file the rows are
still there: the document shows with a missing photo and can be deleted again.
The other order could leave a photo on disk that nobody knows about.
"""
from django.db import connection, transaction
from django.db.models import Q

from . import sealing
from .models import AuditEntry, Capture, Case, Document, Job, Person


def delete_document(document: Document, user=None) -> None:
    with transaction.atomic():
        photos = _remove(Document.objects.filter(pk=document.pk))
        AuditEntry.record("document.deleted", user=user, obj=document, photos=photos)


def delete_person(person: Person, user=None) -> None:
    with transaction.atomic():
        documents = Document.objects.filter(person=person)
        count, photos = documents.count(), _remove(documents)
        AuditEntry.record("person.deleted", user=user, obj=person, documents=count, photos=photos)
        Person.objects.filter(pk=person.pk).delete()


def delete_case(case: Case, user=None) -> None:
    with transaction.atomic():
        ids = list(Document.objects.filter(Q(case=case) | Q(person__case=case)).values_list("pk", flat=True).distinct())
        photos = _remove(Document.objects.filter(pk__in=ids))
        AuditEntry.record("case.deleted", user=user, obj=case, people=case.people.count(), documents=len(ids), photos=photos)
        Case.objects.filter(pk=case.pk).delete()  # takes the people with it


def delete_capture(capture: Capture, user=None) -> None:
    """A photo that was never filed under a document."""
    with transaction.atomic():
        _remove_photos(Capture.objects.filter(pk=capture.pk, document=None))
        AuditEntry.record("capture.deleted", user=user, obj=capture)


def _remove(documents) -> int:
    ids = list(documents.values_list("pk", flat=True))
    photos = _remove_photos(Capture.objects.filter(document__in=ids))
    Job.objects.filter(key__in=[f"read:{pk}" for pk in ids]).delete()
    Document.objects.filter(pk__in=ids).delete()
    return photos


def _remove_photos(captures) -> int:
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA secure_delete=ON")  # overwrite deleted rows instead of leaving them in the file
    ids = list(captures.values_list("pk", flat=True))
    for pk in ids:
        sealing.capture_path(pk).unlink(missing_ok=True)
    Job.objects.filter(key__in=[f"open:{pk}" for pk in ids]).delete()
    captures.delete()
    return len(ids)
