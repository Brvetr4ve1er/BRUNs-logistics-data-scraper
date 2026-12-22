"""People: the list, one person's details, and joining two records of the same person."""
from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_GET

from core.normalization import accent_strip, name_normalize
from field.login import role_required
from field.models import AuditEntry, Case, Document, Person

from . import checklist, values
from .common import current_fields, fingerprint, page, paged
from .matching import (NUMBERS, PERSON_FIELDS, differences, facts_from, has_passport, person_values, similar_people)

APPROVED = Document.Status.APPROVED


def person_fingerprint(person: Person) -> str:
    return fingerprint(person_values(person), person.role, person.case_id)


def matching_words(query: str) -> Q:
    """People whose name, Arabic name or document number contains every word typed."""
    found = Q()
    for word in values.tidy(query).split():
        found &= (Q(normalized_name__contains=name_normalize(word) or word) | Q(full_name_ar__contains=word)
                  | Q(full_name_ar__contains=accent_strip(word))
                  | Q(documents__fields__name__in=NUMBERS, documents__fields__value__icontains=word))
    return found


def move_to_case(person: Person, case: Case | None) -> None:
    """A person's documents always sit in the same family as the person."""
    person.case = case
    person.save(update_fields=["case"])
    Document.objects.filter(person=person).update(case=case)


def clean_person(posted) -> tuple[dict[str, str], dict[str, str]]:
    """(values, errors) for the fields of a person typed into a form."""
    found, errors = {}, {}
    for name in PERSON_FIELDS:
        typed = values.tidy(posted.get(name, ""))
        try:
            found[name] = values.clean(name, typed)
        except ValueError as error:
            found[name], errors[name] = typed, str(error)
    if not found["full_name"] and "full_name" not in errors:
        errors["full_name"] = "A name is required."
    return found, errors


def set_values(person: Person, found: dict[str, str]) -> list[str]:
    """Put text values on a person. Returns the names of the fields that changed."""
    before = person_values(person)
    for name, value in found.items():
        setattr(person, name, value or None if name == "dob" else value)
    return [name for name, value in found.items() if before[name] != value]


@role_required("can_review")
@require_GET
def people(request):
    query = request.GET.get("q", "")
    found = Person.objects.select_related("case").order_by("normalized_name", "pk")
    if query.strip():
        found = found.filter(matching_words(query)).distinct()
    rows = paged(request, found)
    papers = checklist.for_people(list(rows))
    return page(request, "people", {"rows": rows, "members": [papers[p.pk] for p in rows], "q": query, "section": "people"})


@role_required("can_review")
def person(request, pk):
    errors, status = {}, 200
    if request.method == "POST":
        with transaction.atomic():
            found = get_object_or_404(Person.objects.select_related("case"), pk=pk)
            typed, errors = clean_person(request.POST)
            if request.POST.get("seen") != person_fingerprint(found):
                errors, status = {"": "Someone changed this person while you had the page open. Nothing was saved."}, 409
            elif errors:
                status = 422
            else:
                if changed := set_values(found, typed):
                    found.save()
                    AuditEntry.record("person.changed", user=request.user, obj=found, fields=changed)
                messages.success(request, "Saved.")
                return redirect("office:person", pk)
    else:
        found = get_object_or_404(Person.objects.select_related("case"), pk=pk)
    shown = {name: values.show(name, value) for name, value in person_values(found).items()}
    if status == 422:
        shown = typed
    documents = list(found.documents.prefetch_related("fields").order_by("-created_at"))
    disagreeing = []
    for document in documents:
        if document.status == APPROVED:
            facts = facts_from({n: f.value for n, f in current_fields(document).items()})
            if differs := differences(found, facts, document.doc_type, passport_on_file=True):
                disagreeing.append((document, differs))
    return page(request, "person", {
        "person": found, "documents": documents, "disagreeing": disagreeing, "errors": errors, "seen": person_fingerprint(found),
        "form": [(name, label, shown[name], errors.get(name, "")) for name, label in PERSON_FIELDS.items()],
        "similar": _duplicates(found), "section": "people"}, status)


def _duplicates(found: Person):
    return similar_people([n for n in (found.full_name, found.full_name_ar) if n], str(found.dob or ""), found.nationality,
                          exclude_person=found)[:6]


@role_required("is_hub_admin", recent_password=True)
def merge(request, pk, other):
    """Keep `pk`, move everything from `other` to it, and remove `other`."""
    if request.method == "POST":
        with transaction.atomic():
            keep, extra = _pair(pk, other)
            if request.POST.get("seen") != _seen(keep, extra):
                messages.error(request, "One of them changed while you had the page open. Check again.")
                return redirect("office:merge", pk, other)
            _merge(request, keep, extra)
        messages.success(request, "The two records are now one.")
        return redirect("office:person", pk)
    keep, extra = _pair(pk, other)
    mine, theirs = person_values(keep), person_values(extra)
    # The spelling on a passport wins, whichever record holds the passport.
    passport_name = "theirs" if has_passport(extra) and not has_passport(keep) else "mine"
    rows = [{"name": name, "label": label, "mine": values.show(name, mine[name]), "theirs": values.show(name, theirs[name]),
             "differs": bool(mine[name] and theirs[name] and mine[name] != theirs[name]),
             "prefer": passport_name if name == "full_name" else "mine"} for name, label in PERSON_FIELDS.items()]
    return page(request, "merge", {
        "keep": keep, "extra": extra, "rows": rows, "seen": _seen(keep, extra), "keep_count": keep.documents.count(),
        "extra_count": extra.documents.count(), "section": "people"})


def _pair(pk, other) -> tuple[Person, Person]:
    everyone = Person.objects.select_related("case")
    return get_object_or_404(everyone, pk=pk), get_object_or_404(everyone.exclude(pk=pk), pk=other)


def _seen(keep: Person, extra: Person) -> str:
    return fingerprint(person_fingerprint(keep), person_fingerprint(extra))


def _merge(request, keep: Person, extra: Person) -> None:
    mine, theirs = person_values(keep), person_values(extra)
    changed = set_values(keep, {
        name: theirs[name] if theirs[name] and (not mine[name] or request.POST.get(name) == "theirs") else mine[name]
        for name in PERSON_FIELDS})
    keep.save()
    moved = Document.objects.filter(person=extra).update(person=keep)
    move_to_case(keep, keep.case or extra.case)
    AuditEntry.record("person.merged", user=request.user, obj=keep, removed=extra.pk, documents=moved, fields=changed)
    extra.delete()
