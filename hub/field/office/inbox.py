"""The work list: what needs a person first, then what is on its way."""
from django.db.models import Case, Count, Exists, IntegerField, OuterRef, Q, Value, When
from django.views.decorators.http import require_GET

from core.normalization import accent_strip
from field.fields import FIELDS
from field.login import role_required
from field.models import Capture, DocType, Document, FieldValue

from . import values
from .common import EDITABLE, WAITING, current_fields, name_on, page, paged
from .review import viewers

Status = Document.Status
NAMED = ("surname", "given_names", "surname_ar", "given_names_ar", "husband_name", "wife_name", "document_number",
         "national_number")
FILTERS = [("", "To do"), (Status.REVIEW, "Needs review"), (Status.ATTENTION, "Could not be read"),
           (Status.RECEIVING, "Waiting for pages"), (Status.READING, "Being read"),
           (Status.APPROVED, "Approved"), (Status.REJECTED, "Rejected")]


def search(query: str) -> Q:
    """Every word must appear in a name or number on the document, its person, or its family."""
    found = Q()
    for word in values.tidy(query).split():
        # SQLite ignores case only for plain letters, so accented words are tried in several forms.
        either = Q()
        for text in {word, word.upper(), word.lower(), word.capitalize(), accent_strip(word)}:
            either |= (Q(Exists(FieldValue.objects.filter(document=OuterRef("pk"), name__in=NAMED, value__icontains=text)))
                       | Q(case_note__icontains=text) | Q(person__full_name__icontains=text) | Q(case__name__icontains=text))
        found &= either
    return found


@role_required("can_review")
@require_GET
def inbox(request):
    status, doc_type, query = (request.GET.get(k, "") for k in ("status", "type", "q"))
    counts = dict(Document.objects.values_list("status").annotate(n=Count("pk")))
    counts[""] = sum(counts.get(s, 0) for s in (*EDITABLE, *WAITING))
    found = Document.objects.filter(status=status) if status in Status.values else Document.objects.filter(
        status__in=Status.values if query.strip() else (*EDITABLE, *WAITING))
    if doc_type in DocType.values:
        found = found.filter(doc_type=doc_type)
    if query.strip():
        found = found.filter(search(query))
    work_first = Case(When(status__in=EDITABLE, then=Value(0)), When(status__in=WAITING, then=Value(1)), default=Value(2),
                      output_field=IntegerField())
    newest_first = status in (Status.APPROVED, Status.REJECTED)
    found = found.annotate(work=work_first).order_by("work", "-reviewed_at" if newest_first else "created_at", "pk")
    rows = paged(request, found.select_related("person", "case", "captured_by").annotate(received=Count("pages"))
                 .prefetch_related("fields"))
    for document in rows:
        fields = current_fields(document)
        document.name = name_on({n: f.value for n, f in fields.items()})
        document.left = sum(n not in fields or fields[n].needs_check for n in FIELDS[document.doc_type])
        document.viewers = [who for who in viewers(document.pk) if who != request.user.get_username()]
    unplaced = Capture.objects.filter(document=None)
    return page(request, "inbox", {
        "rows": rows, "filters": [(value, label, counts.get(value, 0)) for value, label in FILTERS],
        "status": status, "type": doc_type, "types": DocType.choices, "q": query, "section": "inbox", "Status": Status,
        "to_check": sum(counts.get(s, 0) for s in EDITABLE), "EDITABLE": EDITABLE,
        "unfiled": unplaced.exclude(error="").select_related("device__user").order_by("received_at")[:100],
        "opening": unplaced.filter(error="").count()})
