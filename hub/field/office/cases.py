"""Families: who belongs together, and which papers are still missing."""
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.normalization import name_normalize
from field.login import role_required
from field.models import AuditEntry, Case, Document, Person

from . import checklist, values
from .approve import create_case
from .common import EDITABLE, WAITING, current_fields, name_on, page, paged, posted
from .people import matching_words, move_to_case

Status = Case.Status
NEEDS_ALL_PAPERS = (Status.READY, Status.SUBMITTED)


@role_required("can_review")
def cases(request):
    problem = ""
    if request.method == "POST":
        with transaction.atomic():
            case, problem = create_case(request.user, request.POST.get("name", ""))
        if case:
            return redirect("office:case", case.pk)
    status, query = request.GET.get("status", ""), request.GET.get("q", "")
    counts = dict(Case.objects.values_list("status").annotate(n=Count("pk")))
    counts[""] = sum(n for s, n in counts.items() if s != Status.CLOSED)
    found = Case.objects.filter(status=status) if status in Status.values else Case.objects.all()
    for word in values.tidy(query).split():
        found = found.filter(Q(name__icontains=word) | Q(pk__in=Person.objects.filter(
            normalized_name__contains=name_normalize(word) or word).values("case")))
    if not status and not query.strip():
        found = found.exclude(status=Status.CLOSED)
    rows = paged(request, found.order_by("-created_at", "-pk"))
    lists = checklist.for_cases([c.pk for c in rows])
    for case in rows:
        case.checklist = lists[case.pk]
    return page(request, "cases", {
        "rows": rows, "q": query, "status": status, "section": "cases", "problem": problem, "typed": request.POST.get("name", ""),
        "filters": [("", "Open", counts[""]), *((value, label, counts.get(value, 0)) for value, label in Status.choices)],
    }, 422 if problem else 200)


@role_required("can_review")
def case(request, pk):
    if request.method == "POST":
        _rename(request, pk)
        return redirect("office:case", pk)
    found = get_object_or_404(Case, pk=pk)
    query = request.GET.get("q", "")
    results = (Person.objects.exclude(case=found).select_related("case").filter(matching_words(query)).distinct()
               .order_by("normalized_name")[:20]) if query.strip() else []
    coming = list(Document.objects.filter(status__in=(*EDITABLE, *WAITING)).filter(
        Q(case=found) | Q(case_note__iexact=found.name)).prefetch_related("fields").order_by("created_at")[:30])
    for document in coming:
        document.name = name_on({n: f.value for n, f in current_fields(document).items()})
    papers = checklist.for_cases([pk])[pk]
    return page(request, "case", {
        "case": found, "checklist": papers, "roles": Person.Role.choices, "q": query, "results": results, "coming": coming,
        "steps": [(value, label, value in NEEDS_ALL_PAPERS and not papers.complete)
                  for value, label in Status.choices if value != found.status],
        "slipped": found.status in NEEDS_ALL_PAPERS and not papers.complete, "section": "cases"})


def _rename(request, pk) -> None:
    name = values.tidy(request.POST.get("name", ""))[:120]
    with transaction.atomic():
        found = get_object_or_404(Case, pk=pk)
        if request.POST.get("seen") != found.name:
            messages.error(request, "Someone renamed this family while you had the page open. Nothing was saved.")
        elif not name:
            messages.error(request, "A family needs a name.")
        elif name != found.name:
            found.name = name
            found.save(update_fields=["name"])
            AuditEntry.record("case.renamed", user=request.user, obj=found)
            messages.success(request, "Saved.")


@role_required("can_review")
@require_POST
def case_status(request, pk):
    new = request.POST.get("status")
    if new not in Status.values:
        raise Http404
    with transaction.atomic():
        found = get_object_or_404(Case, pk=pk)
        if request.POST.get("seen") != found.status:
            messages.error(request, "Someone changed the status while you had the page open. Nothing was done.")
        elif new in NEEDS_ALL_PAPERS and not checklist.for_cases([pk])[pk].complete:
            messages.error(request, "Some required documents are still missing, so the status stays as it was.")
        else:
            found.status, found.closed_at = new, timezone.now() if new == Status.CLOSED else None
            found.save(update_fields=["status", "closed_at"])
            AuditEntry.record("case.status", user=request.user, obj=found, to=new)
            messages.success(request, "Status changed.")
    return redirect("office:case", pk)


@role_required("can_review")
@require_POST
def add_person(request, pk):
    role = request.POST.get("role")
    if role not in Person.Role.values:
        messages.error(request, "Choose the person's place in the family. It decides which documents are required.")
        return redirect("office:case", pk)
    with transaction.atomic():
        found = get_object_or_404(Case, pk=pk)
        if request.POST.get("person"):
            person = posted(request, "person", Person.objects.all())
            person.role = role
            person.save(update_fields=["role"])
            move_to_case(person, found)
            AuditEntry.record("case.person_added", user=request.user, obj=found, person=person.pk)
        else:
            try:
                name = values.clean("full_name", request.POST.get("full_name", ""))
            except ValueError as error:
                messages.error(request, str(error))
                return redirect("office:case", pk)
            if not name:
                messages.error(request, "Type the person's name.")
                return redirect("office:case", pk)
            person = Person.objects.create(case=found, role=role, full_name=name)
            AuditEntry.record("person.created", user=request.user, obj=person, case=pk)
    messages.success(request, "Added.")
    return redirect("office:case", pk)


@role_required("can_review")
@require_POST
def case_person(request, pk, person_id):
    """Change someone's role, or take them out of the family."""
    with transaction.atomic():
        found = get_object_or_404(Case, pk=pk)
        person = get_object_or_404(Person, pk=person_id, case=found)
        if request.POST.get("action") == "remove":
            move_to_case(person, None)
            AuditEntry.record("case.person_removed", user=request.user, obj=found, person=person.pk)
            messages.success(request, "Taken out of the family. The person and their documents are kept.")
        elif request.POST.get("role") in Person.Role.values:
            person.role = request.POST["role"]
            person.save(update_fields=["role"])
            AuditEntry.record("person.changed", user=request.user, obj=person, fields=["role"])
            messages.success(request, "Role changed.")
    return redirect("office:case", pk)
