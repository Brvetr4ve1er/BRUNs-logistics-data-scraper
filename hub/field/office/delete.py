"""Pages that ask once more before something is gone for good."""
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from field import records
from field.login import role_required
from field.models import Capture, Case, Document, Person

from .common import page

FAILED = "A photo could not be deleted because another program is using it. Try again in a moment."


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _ask(request, delete, *, section: str, title: str, lines: list[str], back: str, after: str):
    if request.method == "POST":
        try:
            delete()
        except OSError:
            messages.error(request, FAILED)
            return redirect(back)
        messages.success(request, "Deleted.")
        return redirect(after)
    return page(request, "confirm", {
        "section": section, "title": title, "button": "Delete for good", "back": back,
        "lines": [*lines, "This cannot be undone. Backups keep a copy until they are replaced."]})


@role_required("is_hub_admin", recent_password=True)
def document(request, pk):
    found = get_object_or_404(Document, pk=pk)
    return _ask(request, lambda: records.delete_document(found, request.user), section="inbox",
                title="Delete this document?", back=reverse("office:document", args=[pk]), after="office:inbox",
                lines=[f"{found.get_doc_type_display()}, with {_plural(found.pages.count(), 'photo', 'photos')} "
                       "and everything read from it."])


@role_required("is_hub_admin", recent_password=True)
def unfiled(request, pk):
    found = get_object_or_404(Capture, pk=pk, document=None)
    return _ask(request, lambda: records.delete_capture(found, request.user), section="inbox", title="Delete this photo?",
                back=reverse("office:unfiled", args=[pk]), after="office:inbox",
                lines=["The phone no longer has it, so this may be the only copy."])


@role_required("is_hub_admin", recent_password=True)
def person(request, pk):
    found = get_object_or_404(Person, pk=pk)
    return _ask(request, lambda: records.delete_person(found, request.user), section="people",
                title=f"Delete {found.full_name}?", back=reverse("office:person", args=[pk]), after="office:people",
                lines=[f"The person and {_plural(found.documents.count(), 'document', 'documents')}, with the photos."])


@role_required("is_hub_admin", recent_password=True)
def case(request, pk):
    found = get_object_or_404(Case, pk=pk)
    documents = Document.objects.filter(Q(case=found) | Q(person__case=found)).distinct().count()
    lines = [f"{_plural(found.people.count(), 'person', 'people')} and {_plural(documents, 'document', 'documents')}, "
             "with all photos."]
    if left := Document.objects.filter(case=None, person=None, case_note__iexact=found.name).count():
        lines.append(f"{_plural(left, 'other document has', 'other documents have')} this family name and no owner yet. "
                     "Delete those from the inbox.")
    return _ask(request, lambda: records.delete_case(found, request.user), section="cases",
                title=f"Delete the family {found.name}?", back=reverse("office:case", args=[pk]), after="office:cases",
                lines=lines)
