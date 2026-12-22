"""A CSV file of approved data, for Excel."""
import csv
import io
import re

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from field.login import role_required
from field.models import AuditEntry, Case, DocType, Document, Person

from . import checklist
from .common import current_fields, page

P, I, B = DocType.PASSPORT, DocType.ID_CARD, DocType.BIRTH_CERTIFICATE
# Heading -> the documents to take the value from, best first, and the field.
FROM_DOCUMENTS = {
    "Passport number": ((P,), "document_number"), "Passport issued": ((P,), "issue_date"),
    "Passport expires": ((P,), "expiry_date"), "Place of birth": ((P, B, I), "place_of_birth"),
    "National number": ((I, P, B), "national_number"), "ID card number": ((I,), "document_number"),
    "ID card expires": ((I,), "expiry_date"), "Father": ((B,), "father_name"), "Mother": ((B,), "mother_name"),
}
HEADINGS = ["Family", "Role", "Name", "Name (Arabic)", "Date of birth", "Sex", "Nationality", *FROM_DOCUMENTS,
            "Approved documents", "Missing documents"]
SEPARATORS = {"semicolon": ";", "comma": ","}


def safe(value) -> str:
    """Keep Excel from running a value as a formula, or from rounding long numbers and dropping leading zeros."""
    text = str(value or "")
    risky = text.lstrip()[:1] in tuple("=+-@\uff1d\uff0b\uff0d\uff20") or text[:1] in ("\t", "\r", "\n")
    mangled = re.fullmatch(r"0\d+|\d{12,}", text)
    return "'" + text if text.strip() and (risky or mangled) else text


def people_for(case: Case | None):
    if case:
        return Person.objects.filter(case=case)
    return Person.objects.filter(documents__status=Document.Status.APPROVED).distinct()


def build_csv(people: list[Person], separator: str) -> str:
    papers = {}
    approved = Document.objects.filter(person__in=people, status=Document.Status.APPROVED)
    for document in approved.order_by("reviewed_at").prefetch_related("fields"):
        papers[document.person_id, document.doc_type] = {n: f.value for n, f in current_fields(document).items()}
    members = checklist.for_people(people)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=separator, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADINGS)
    for person in people:
        member = members[person.pk]
        writer.writerow(map(safe, [
            person.case.name if person.case else "", person.get_role_display(), person.full_name, person.full_name_ar,
            person.dob, person.sex, person.nationality,
            *(next((v for t in types if (v := papers.get((person.pk, t), {}).get(name))), "")
              for types, name in FROM_DOCUMENTS.values()),
            ", ".join(member.approved), ", ".join(member.missing)]))
    return "\ufeff" + out.getvalue()


@role_required("is_hub_admin", recent_password=True)
def export(request):
    wanted = request.POST.get("case") or request.GET.get("case") or ""
    case = get_object_or_404(Case, pk=wanted) if wanted.isdecimal() else None
    if request.method == "POST":
        people = list(people_for(case).select_related("case").order_by("case__name", "case", "pk"))
        content = build_csv(people, SEPARATORS.get(request.POST.get("separator"), ";"))
        AuditEntry.record("export", user=request.user, obj=case, rows=len(people))
        name = f"family-{case.pk}" if case else "people"
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{name}-{timezone.localdate():%Y-%m-%d}.csv"'
        response["Cache-Control"] = "no-store"
        return response
    return page(request, "export", {
        "case": case, "cases": Case.objects.order_by("-created_at")[:500], "everyone": people_for(None).count(),
        "headings": HEADINGS, "section": "export"})
