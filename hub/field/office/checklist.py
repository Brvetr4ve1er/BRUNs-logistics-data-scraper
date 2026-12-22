"""Which papers each person still needs. Only approved documents count."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from core.business.completeness import REQUIRED_DOCS_BY_ROLE
from field.models import DocType, Document, FieldValue, Person

from .values import expiry_note

ROLE_ORDER = list(Person.Role.values)


@dataclass
class Item:
    label: str
    document: Document | None
    note: str = ""


@dataclass
class Member:
    person: Person
    required: list[Item]
    others: list[Item]

    @property
    def missing(self) -> list[str]:
        return [item.label for item in self.required if item.document is None]

    @property
    def approved(self) -> list[str]:
        return [item.label for item in (*self.required, *self.others) if item.document]


@dataclass
class Checklist:
    members: list[Member] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(len(m.required) for m in self.members)

    @property
    def done(self) -> int:
        return self.total - sum(len(m.missing) for m in self.members)

    @property
    def complete(self) -> bool:
        return bool(self.members) and self.done == self.total


def required_for(role: str) -> list[str]:
    return REQUIRED_DOCS_BY_ROLE.get(role, REQUIRED_DOCS_BY_ROLE["default"])


def for_people(people: list[Person]) -> dict[int, Member]:
    """One query for the documents and one for the expiry dates, however many people."""
    papers = defaultdict(dict)
    for document in Document.objects.filter(person__in=people, status=Document.Status.APPROVED).order_by("reviewed_at"):
        papers[document.person_id][document.doc_type] = document  # the latest of each type
    expiry = dict(FieldValue.objects.filter(document__person__in=people, document__status=Document.Status.APPROVED,
                                            name="expiry_date").values_list("document", "value"))
    members = {}
    for person in people:
        mine = papers[person.pk]
        required = required_for(person.role)
        members[person.pk] = Member(
            person,
            [_item(kind, mine.get(kind), expiry) for kind in required],
            [_item(kind, document, expiry) for kind, document in mine.items() if kind not in required])
    return members


def _item(kind: str, document: Document | None, expiry: dict) -> Item:
    return Item(DocType(kind).label, document, expiry_note(expiry.get(document.pk, "")) if document else "")


def for_cases(case_ids: list[int]) -> dict[int, Checklist]:
    people = sorted(Person.objects.filter(case__in=case_ids),
                    key=lambda p: (ROLE_ORDER.index(p.role), p.dob or date.max, p.pk))
    members = for_people(people)
    lists = {pk: Checklist() for pk in case_ids}
    for person in people:
        lists[person.case_id].members.append(members[person.pk])
    return lists
