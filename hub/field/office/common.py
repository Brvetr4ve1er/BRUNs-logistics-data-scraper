"""Small helpers the office pages share."""
import hashlib
import json

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, render

from field.fields import FIELDS
from field.models import Document, FieldValue

EDITABLE = (Document.Status.REVIEW, Document.Status.ATTENTION)
WAITING = (Document.Status.RECEIVING, Document.Status.READING)
PAGE_SIZE = 40


def page(request, template: str, context: dict | None = None, status: int = 200):
    response = render(request, f"office/{template}.html", context, status=status)
    # Not kept by the browser: nothing to find after signing out, and "back" never shows old values.
    response["Cache-Control"] = "no-store"
    return response


def fingerprint(*parts) -> str:
    """Changes when the data does. Forms send it back, so nobody overwrites what they have not seen."""
    return hashlib.sha256(json.dumps(parts, default=str, ensure_ascii=False).encode()).hexdigest()[:20]


def paged(request, rows):
    return Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))


def posted(request, name: str, rows):
    """The row whose id was sent in a form."""
    sent = request.POST.get(name, "")
    if not sent.isdecimal():
        raise Http404
    return get_object_or_404(rows, pk=sent)


def current_fields(document: Document) -> dict[str, FieldValue]:
    """The fields that belong to the document's present type. Changing the type can leave others behind."""
    return {f.name: f for f in document.fields.all() if f.name in FIELDS[document.doc_type]}


def name_on(values: dict[str, str]) -> str:
    """Whose document this is, in the words of the document."""
    for names, joiner in ((("surname", "given_names"), " "), (("surname_ar", "given_names_ar"), " "),
                          (("husband_name", "wife_name"), " and ")):
        if found := [values[n] for n in names if values.get(n)]:
            return joiner.join(found)
    return ""


def in_sentence(label: str) -> str:
    """For the middle of a sentence: "national ID card", not "National ID card"."""
    return label[:1].lower() + label[1:]
