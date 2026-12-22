"""Who a document may belong to, and why. A person always makes the choice."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace

from django.db.models import Q

from core.matching import REVIEW_THRESHOLD, calculate_similarity, score_names
from core.normalization import name_normalize
from field.fields import LABELS
from field.models import Case, DocType, Document, FieldValue, Person

from .common import in_sentence
from .values import show

PERSON_FIELDS = {"full_name": "Name", "full_name_ar": "Name (Arabic)", "dob": "Date of birth", "sex": "Sex",
                 "nationality": "Nationality"}
NUMBERS = ("document_number", "national_number")


@dataclass
class Difference:
    field: str
    label: str
    on_file: str
    here: str
    prefer_here: bool = False


@dataclass
class Candidate:
    person: Person
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    same_number: bool = False
    likely: bool = True
    differences: list[Difference] = field(default_factory=list)


def facts_from(values: dict[str, str]) -> dict[str, str]:
    """What a document says about its holder, under the names Person uses."""
    def joined(*names):
        return " ".join(values[n] for n in names if values.get(n))
    return {"full_name": joined("surname", "given_names"), "full_name_ar": joined("surname_ar", "given_names_ar"),
            **{name: values.get(name, "") for name in ("dob", "sex", "nationality")}}


def person_values(person: Person) -> dict[str, str]:
    return {name: str(getattr(person, name) or "") for name in PERSON_FIELDS}


def has_passport(person: Person, other_than: Document | None = None) -> bool:
    passports = Document.objects.filter(person=person, doc_type=DocType.PASSPORT, status=Document.Status.APPROVED)
    return passports.exclude(pk=other_than.pk if other_than else None).exists()


def differences(person: Person, facts: dict[str, str], doc_type: str, passport_on_file: bool) -> list[Difference]:
    """Where a document disagrees with the person. Only a first passport suggests replacing the name."""
    found = []
    for name, on_file in person_values(person).items():
        here = facts.get(name, "")
        is_name = name.startswith("full_name")
        if is_name and doc_type != DocType.PASSPORT:
            same = name_normalize(on_file) == name_normalize(here)
        else:
            same = on_file == here
        if on_file and here and not same:
            prefer = name == "full_name" and doc_type == DocType.PASSPORT and not passport_on_file
            found.append(Difference(name, PERSON_FIELDS[name], show(name, on_file), show(name, here), prefer))
    return found


def likely_families(case_note: str) -> list[Case]:
    """Open families that carry the name typed on the phone, or already hold documents with it."""
    if not case_note:
        return []
    wanted = name_normalize(case_note)
    cases = Case.objects.exclude(status=Case.Status.CLOSED)
    used = set(cases.filter(documents__case_note__iexact=case_note).values_list("pk", flat=True))
    return [c for c in cases.order_by("-created_at") if c.pk in used or name_normalize(c.name) == wanted]


def candidates(document: Document, values: dict[str, str], limit: int = 12) -> list[Candidate]:
    facts = facts_from(values)
    probes = [name for name in (facts["full_name"], facts["full_name_ar"],
                                values.get("husband_name"), values.get("wife_name")) if name]
    found = similar_people(probes, facts["dob"], facts["nationality"], exclude_document=document,
                           numbers={n: values[n] for n in NUMBERS if values.get(n)}, doc_type=document.doc_type)
    by_person = {c.person.pk: c for c in found}

    families = [c.pk for c in likely_families(document.case_note)]
    if families:
        label = in_sentence(DocType(document.doc_type).label)
        have = set(Document.objects.filter(person__case__in=families, doc_type=document.doc_type,
                                           status=Document.Status.APPROVED).values_list("person_id", flat=True))
        # Everyone in the family is offered: a bank statement or an Arabic certificate may match no name.
        for person in Person.objects.filter(case__in=families).select_related("case"):
            candidate = by_person.setdefault(person.pk, Candidate(person, likely=False))
            candidate.score += 0.1
            candidate.reasons.append("In the family typed on the phone")
            if person.pk not in have:
                candidate.score += 0.05
                candidate.reasons.append(f"Has no {label} yet")
    ranked = sorted(by_person.values(), key=lambda c: (not c.likely, not c.same_number, -c.score, c.person.pk))[:limit]
    for candidate in ranked:
        describe_differences(candidate, facts, document)
    return ranked


def describe_differences(candidate: Candidate, facts: dict[str, str], document: Document) -> None:
    candidate.differences = differences(candidate.person, facts, document.doc_type,
                                        has_passport(candidate.person, other_than=document))


def similar_people(names: list[str], dob: str = "", nationality: str = "", *, numbers: dict[str, str] | None = None,
                   doc_type: str = "", exclude_document: Document | None = None,
                   exclude_person: Person | None = None) -> list[Candidate]:
    """People with the same number, or whose name, birth date and nationality come close enough."""
    same_number = _people_by_number(numbers or {}, doc_type, exclude_document)
    probes = [name_normalize(n) for n in names]
    born = date.fromisoformat(dob) if dob else None
    found = []
    for person in Person.objects.select_related("case").exclude(pk=exclude_person.pk if exclude_person else None):
        candidate = Candidate(person, same_number=person.pk in same_number,
                              reasons=[f"Same {label} as an approved document" for label in same_number.get(person.pk, [])])
        _compare_names(candidate, probes, born, nationality)
        if candidate.same_number or candidate.score >= REVIEW_THRESHOLD:
            found.append(candidate)
    return sorted(found, key=lambda c: (not c.same_number, -c.score, c.person.pk))


def _compare_names(candidate: Candidate, probes: list[str], born: date | None, nationality: str) -> None:
    person = candidate.person
    pairs = [(probe, known) for probe in probes for known in (person.normalized_name, name_normalize(person.full_name_ar))
             if known]
    if not pairs:
        return
    # Word order does not matter to the scorer, so "Amine BENALI" and "BENALI Amine" score as equal.
    probe, known = max(pairs, key=lambda pair: score_names(*pair))
    candidate.score, parts = calculate_similarity(
        SimpleNamespace(normalized_name=probe, dob=born, nationality=nationality),
        SimpleNamespace(normalized_name=known, dob=person.dob, nationality=person.nationality))
    if probe == known:
        candidate.reasons.append("Same name")
    elif sorted(probe.split()) == sorted(known.split()):
        candidate.reasons.append("Same names in another order")
    else:
        candidate.reasons.append(f"Similar name ({parts['name']:.0%})")
    if born and person.dob:
        if born == person.dob:
            candidate.reasons.append("Same date of birth")
        else:
            candidate.warnings.append("Different date of birth")
    if nationality and person.nationality and nationality != person.nationality:
        candidate.warnings.append("Different nationality")


def _people_by_number(numbers: dict[str, str], doc_type: str, exclude: Document | None) -> dict[int, list[str]]:
    wanted = Q(pk__in=[])
    for name, value in numbers.items():
        match = Q(name=name, value=value)
        # The national number is the same on every paper; other numbers only mean something within one type.
        wanted |= match if name == "national_number" else match & Q(document__doc_type=doc_type)
    found = defaultdict(list)
    rows = FieldValue.objects.filter(wanted, document__person__isnull=False, document__status=Document.Status.APPROVED)
    for person_id, name in rows.exclude(document=exclude).values_list("document__person", "name").distinct():
        found[person_id].append(LABELS[name].lower().removesuffix(" (nin)"))
    return found
