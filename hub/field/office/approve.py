"""Approving a document and saying whose it is. Nothing is ever joined without a person choosing it."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from core.normalization import name_normalize
from field.login import role_required
from field.models import AuditEntry, Case, DocType, Document, Person

from . import values
from .common import EDITABLE, current_fields, in_sentence, name_on, page, posted
from .matching import (PERSON_FIELDS, Candidate, candidates, describe_differences, facts_from, likely_families, person_values)
from .people import matching_words, person_fingerprint, set_values
from .review import CHANGED, load, document_fingerprint

# Whom a paper is usually filed under, following the checklist.
USUAL_ROLE = {DocType.MARRIAGE_CERTIFICATE: ("spouse", "wife_name"), DocType.FAMILY_BOOK: ("head", "husband_name")}


@role_required("can_review")
def approve(request, pk):
    problem = ""
    if request.method == "POST":
        with transaction.atomic():
            document, found = _ready(request, pk)
            if document:
                attach = _attach_existing if "person" in request.POST else _attach_new
                problem = attach(request, document, found)
        if document and not problem:
            messages.success(request, "Approved.")
            return redirect(reverse("office:next") + f"?after={pk}")
    else:
        document, found = _ready(request, pk)
    if document is None:
        return redirect("office:document", pk)
    return _choose(request, document, found, problem)


def _ready(request, pk) -> tuple[Document | None, dict[str, str]]:
    """The document and its values, if it can be approved exactly as this person saw it."""
    document = load(pk)
    fields = current_fields(document)
    seen = request.POST.get("seen") or request.GET.get("seen")
    if document.status not in EDITABLE or seen != document_fingerprint(document, fields):
        messages.error(request, CHANGED)
    elif values.blocking(document.doc_type, fields):
        messages.error(request, "Some fields still need to be checked before this can be approved.")
    else:
        return document, {name: f.value for name, f in fields.items()}
    return None, {}


def _choose(request, document: Document, found: dict[str, str], problem: str):
    options = candidates(document, found)
    if document.person and document.person_id not in {c.person.pk for c in options}:  # approved before, then reopened
        options.insert(0, Candidate(document.person))
        describe_differences(options[0], facts_from(found), document)
    query = request.GET.get("q", "")
    if query.strip():
        others = Person.objects.select_related("case").filter(matching_words(query)).distinct().order_by("normalized_name")
        options = [Candidate(person, reasons=["Found by your search"]) for person in others[:20]]
        for option in options:
            describe_differences(option, facts_from(found), document)
    for option in options:
        option.seen = person_fingerprint(option.person)
        if option.person.pk == document.person_id:
            option.reasons.insert(0, "Attached to this document before")
    families = likely_families(document.case_note)
    role, name_field = USUAL_ROLE.get(document.doc_type, ("", ""))
    facts = facts_from(found)
    new = {"full_name": facts["full_name"] or found.get(name_field, ""), "full_name_ar": facts["full_name_ar"],
           "role": role, "case": str(families[0].pk) if families else "new" if document.case_note else "",
           "case_name": document.case_note or found.get("surname", "")}
    if values.ARABIC.search(new["full_name"]):
        new["full_name"], new["full_name_ar"] = "", new["full_name"]
    if request.method == "POST":
        new |= {name: request.POST[name] for name in new if name in request.POST}
    offered = {c.pk for c in families}
    return page(request, "approve", {
        "document": document, "kind": in_sentence(document.get_doc_type_display()), "name": name_on(found),
        "options": [o for o in options if o.likely], "family": [o for o in options if not o.likely],
        "seen": document_fingerprint(document, current_fields(document)), "problem": problem, "q": query, "new": new,
        "facts": [(label, values.show(n, facts[n])) for n, label in PERSON_FIELDS.items() if facts[n]],
        "roles": Person.Role.choices, "families": families, "section": "inbox",
        "other_families": Case.objects.exclude(status=Case.Status.CLOSED).exclude(pk__in=offered).order_by("-created_at")[:300],
        "shown": ",".join(str(o.person.pk) for o in options)}, 422 if problem else 200)


def _attach_existing(request, document: Document, found: dict[str, str]) -> str:
    person = posted(request, "person", Person.objects.select_related("case"))
    if request.POST.get("person_seen") != person_fingerprint(person):
        return "Someone changed this person a moment ago. Look at the differences again."
    facts, on_file = facts_from(found), person_values(person)
    replace = set(request.POST.getlist("replace"))
    updates = {name: value for name, value in facts.items() if value and (not on_file[name] or name in replace)}
    if updates := {n: v for n, v in updates.items() if not (n == "full_name" and values.ARABIC.search(v))}:
        changed = set_values(person, updates)
        person.save()
        if changed:
            AuditEntry.record("person.changed", user=request.user, obj=person, fields=changed)
    _finish(request, document, person)
    return ""


def _attach_new(request, document: Document, found: dict[str, str]) -> str:
    try:
        full_name = values.clean("full_name", request.POST.get("full_name", ""))
        full_name_ar = values.clean("full_name_ar", request.POST.get("full_name_ar", ""))
    except ValueError as error:
        return str(error)
    if not full_name:
        return "Type the person's name in Latin letters."
    if request.POST.get("role") not in Person.Role.values:
        return "Choose the person's place in the family. It decides which documents are required."
    shown = set(request.POST.get("shown", "").split(","))
    if any(str(c.person.pk) not in shown for c in candidates(document, found) if c.likely):
        return "A colleague just added someone who may be the same person. Check the list again."
    case, problem = _chosen_case(request)
    if problem:
        return problem
    person = Person(case=case, role=request.POST["role"])
    set_values(person, {**facts_from(found), "full_name": full_name, "full_name_ar": full_name_ar})
    person.save()
    AuditEntry.record("person.created", user=request.user, obj=person)
    _finish(request, document, person)
    return ""


def _chosen_case(request) -> tuple[Case | None, str]:
    choice = request.POST.get("case", "")
    if not choice:
        return None, ""
    if choice != "new":
        case = posted(request, "case", Case.objects.all())
        return case, "That family was closed. Choose again." if case.status == Case.Status.CLOSED else ""
    return create_case(request.user, request.POST.get("case_name", ""))


def create_case(user, name: str) -> tuple[Case | None, str]:
    """A new family, unless its name would be confused with one that is still open."""
    name = values.tidy(name)[:120]
    if not name:
        return None, "Give the new family a name."
    names = Case.objects.exclude(status=Case.Status.CLOSED).values_list("name", flat=True)
    if name_normalize(name) in {name_normalize(n) for n in names}:
        return None, ("There is already an open family with this name. Choose it from the list, "
                      "or add something that tells them apart, such as the town.")
    case = Case.objects.create(name=name)
    AuditEntry.record("case.created", user=user, obj=case)
    return case, ""


def _finish(request, document: Document, person: Person) -> None:
    document.person, document.case = person, person.case
    document.status, document.note = Document.Status.APPROVED, ""
    document.reviewed_by, document.reviewed_at = request.user, timezone.now()
    document.save(update_fields=["person", "case", "status", "note", "reviewed_by", "reviewed_at"])
    AuditEntry.record("document.approved", user=request.user, obj=document, person=person.pk)
