"""Checking and approving documents: rules, colleagues working at once, hostile text, and the photos."""
import json
import uuid

import pytest
from django.core.cache import cache
from django.utils import timezone

from field import sealing
from field.models import AuditEntry, Capture, Case, Document, FieldValue, Job, Person
from field.office import matching, values
from field.office.common import current_fields
from field.office.review import document_fingerprint

GOOD = {"surname": "BENALI", "given_names": "AMINE", "document_number": "123456789", "nationality": "DZA",
        "dob": "1985-03-12", "sex": "M", "expiry_date": "2031-05-01"}
OPTIONAL = {"place_of_birth": "", "issue_date": "", "national_number": ""}


@pytest.fixture
def make_document(db, jpeg):
    def make(doc_type="PASSPORT", status="review", found=GOOD, level="C", confirmed=False, pages=1, case_note="Benali", **extra):
        document = Document.objects.create(pk=uuid.uuid7(), doc_type=doc_type, status=status, case_note=case_note,
                                           page_count=pages, **extra)
        for page in range(1, pages + 1):
            capture = Capture.objects.create(pk=uuid.uuid7(), document=document, page=page, sha256="0" * 64, size=1)
            sealing.store(capture.pk, sealing.seal({"page": page}, jpeg))
        when = timezone.now() if confirmed else None
        for name, value in found.items():
            FieldValue.objects.create(document=document, name=name, value=value, read_value=value, level=level, confirmed_at=when)
        return document
    return make


@pytest.fixture
def sara(client, make_user):
    client.force_login(make_user("sara", "reviewer"))
    return client


def seen(html: str, name: str) -> str:
    """The token in the form of one field, as the browser would send it back."""
    return html.split(f'id="f-{name}"')[1].split('name="seen" value="')[1].split('"')[0]


def save(client, document, name, value, token=None, **headers):
    token = token or seen(client.get(f"/documents/{document.pk}/").text, name)
    return client.post(f"/documents/{document.pk}/fields/{name}/", {"value": value, "seen": token}, headers=headers)


def token_of(document):
    fresh = Document.objects.get(pk=document.pk)
    return document_fingerprint(fresh, current_fields(fresh))


# ─── Values ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, typed, stored", [
    ("dob", "12/03/1985", "1985-03-12"), ("dob", "12031985", "1985-03-12"), ("dob", "1-2-1985", "1985-02-01"),
    ("dob", "1985-03-12", "1985-03-12"), ("sex", "f", "F"), ("nationality", "dza", "DZA"),
    ("document_number", "12 34 56 789", "123456789"), ("surname", "  BEN   ALI\u202e ", "BEN ALI"),
    ("surname_ar", "بن علي", "بن علي"), ("father_name", "أحمد", "أحمد"),
    ("national_number", "1 0985 0312 0000 0000 1", "109850312000000001"),
    ("surname", "", "")])
def test_typed_values_are_stored_in_one_form(name, typed, stored):
    assert values.clean(name, typed) == stored


@pytest.mark.parametrize("name, typed", [
    ("dob", "31/02/1985"), ("dob", "12/03/85"), ("dob", "01/01/2999"), ("dob", "01/01/1850"), ("sex", "X"),
    ("nationality", "DZ4"), ("nationality", "ALG"), ("surname", "بن علي"), ("surname", "<b>BENALI"), ("surname", "BENAL1"),
    ("surname_ar", "BENALI"), ("document_number", "<<<<"), ("national_number", "1098"), ("registration_year", "85"),
    ("surname", "A" * 201)])
def test_values_that_cannot_be_right_are_refused(name, typed):
    with pytest.raises(ValueError):
        values.clean(name, typed)


# ─── One field ────────────────────────────────────────────────────────────────

def test_confirming_keeps_what_the_machine_read_and_moves_on(sara, make_document):
    document = make_document(found=GOOD | {"surname": "BENAL1"} | OPTIONAL)
    response = save(sara, document, "surname", "BENALI")
    assert response.status_code == 302 and response.headers["Location"].endswith("?focus=given_names#f-given_names")
    field = document.fields.get(name="surname")
    assert (field.value, field.read_value, field.confirmed_by.username) == ("BENALI", "BENAL1", "sara")
    assert field.confirmed_at and AuditEntry.objects.get(action="field.changed").detail == {"field": "surname"}
    assert "The machine read: BENAL1" in sara.get(f"/documents/{document.pk}/").text


def test_a_wrong_value_is_explained_and_not_saved(sara, make_document):
    document = make_document()
    response = save(sara, document, "dob", "31/02/1985")
    assert response.status_code == 422 and "This date does not exist" in response.text and 'value="31/02/1985"' in response.text
    assert document.fields.get(name="dob").confirmed_at is None
    assert save(sara, document, "surname", "").status_code == 422, "a required field cannot be confirmed empty"


def test_dates_must_be_in_order_but_only_against_certain_values(sara, make_document):
    document = make_document(found=GOOD | OPTIONAL | {"issue_date": "2035-01-01", "expiry_date": "2020-01-01"})
    assert save(sara, document, "expiry_date", "01/05/2031").status_code == 302, "the wrong issue date is not checked yet"
    response = save(sara, document, "issue_date", "02/05/2031")
    assert response.status_code == 422
    assert save(sara, document, "issue_date", "02/05/2021").status_code == 302


def test_a_value_the_reader_proved_still_has_to_make_sense(sara, make_document):
    document = make_document(confirmed=True, found=GOOD | OPTIONAL | {"expiry_date": "1980-01-01"})
    assert "must come after" in sara.get(f"/documents/{document.pk}/").text
    assert sara.get(f"/documents/{document.pk}/approve/?seen={token_of(document)}").status_code == 302


def test_two_people_on_one_field_never_overwrite_each_other(sara, make_user, make_document):
    from django.test import Client
    document = make_document()
    old = seen(sara.get(f"/documents/{document.pk}/").text, "surname")
    other = Client()
    other.force_login(make_user("yacine", "reviewer"))
    assert save(other, document, "surname", "BEN ALI").status_code == 302
    response = save(sara, document, "surname", "BENALLI", token=old)
    assert response.status_code == 409 and "yacine changed this" in response.text and "You typed: BENALLI" in response.text
    assert document.fields.get(name="surname").value == "BEN ALI"
    assert save(sara, document, "surname", "BEN ALI", token=old).status_code == 302, "agreeing is not a conflict"
    assert save(sara, document, "given_names", "AMINE").status_code == 302, "other fields are unaffected"


def test_script_gets_only_the_panel_and_no_second_log_entry(sara, make_document):
    document = make_document()
    token = seen(sara.get(f"/documents/{document.pk}/").text, "surname")
    response = save(sara, document, "surname", "BENALI", token=token, **{"X-Partial": "1"})
    assert response.status_code == 200 and "<html" not in response.text and "Checked by sara" in response.text
    assert AuditEntry.objects.filter(action="document.viewed").count() == 1


def test_fields_of_a_decided_document_are_closed(sara, make_document):
    document = make_document(status="approved", confirmed=True)
    assert save(sara, document, "surname", "X", token="x").status_code == 409
    assert sara.post(f"/documents/{document.pk}/fields/nonsense/", {"value": "x"}).status_code == 404


def test_hostile_text_is_shown_as_text(sara, make_document):
    evil = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
    document = make_document(found=GOOD | {"surname": evil}, case_note="<svg onload=alert(3)>")
    document.fields.update(note="<b onmouseover=alert(4)>", source_box=['"><script>', 0, 1, 1])
    Capture.objects.create(pk=uuid.uuid7(), sha256="0" * 64, size=1, error=evil)
    person = Person.objects.create(full_name=evil, case=Case.objects.create(name=evil))
    for path in ("/", f"/documents/{document.pk}/", "/people/", f"/people/{person.pk}/", "/families/",
                 f"/families/{person.case_id}/", f"/?q={evil}"):
        html = sara.get(path).text
        assert "<script>alert" not in html and "<img src=x" not in html and "<svg onload" not in html and "<b onmouse" not in html
        assert "style=" not in html and "onclick" not in html, "the security policy would block it"


# ─── Approving ────────────────────────────────────────────────────────────────

def approve(client, document, token=None, **data):
    return client.post(f"/documents/{document.pk}/approve/", {
        "seen": token or token_of(document), "full_name": "BENALI AMINE", "full_name_ar": "", "role": "head", "case": "new",
        "case_name": "Benali", **data})


@pytest.mark.parametrize("problem", ["empty", "unchecked", "no row"])
def test_the_server_refuses_approval_until_everything_is_checked(sara, make_document, problem):
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    if problem == "empty":
        document.fields.filter(name="sex").update(value="")
    elif problem == "unchecked":
        document.fields.filter(name="issue_date").update(confirmed_at=None)
    else:
        document.fields.filter(name="issue_date").delete()
    assert approve(sara, document).status_code == 302
    assert Document.objects.get().status == "review" and not Person.objects.exists()


def test_approval_creates_the_person_and_the_family(sara, make_document):
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    page = sara.get(f"/documents/{document.pk}/approve/?seen={token_of(document)}")
    assert page.status_code == 200 and "BENALI AMINE" in page.text
    assert approve(sara, document, role="").status_code == 422, "the role decides the checklist, so it is asked"
    assert approve(sara, document).headers["Location"] == f"/next/?after={document.pk}"
    document.refresh_from_db()
    person = Person.objects.get()
    assert (document.status, document.person, document.case) == ("approved", person, person.case)
    assert (str(person.dob), person.sex, person.nationality, person.role, person.case.name) == (
        "1985-03-12", "M", "DZA", "head", "Benali")
    assert document.reviewed_by.username == "sara" and document.reviewed_at
    assert AuditEntry.objects.filter(action="document.approved").count() == 1


def test_only_what_the_reviewer_saw_can_be_approved(sara, make_document):
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    old = token_of(document)
    document.fields.filter(name="surname").update(value="OTHER")
    assert approve(sara, document, token=old).status_code == 302
    assert Document.objects.get().status == "review"


def test_known_people_are_suggested_with_reasons_and_never_merged(sara, make_document):
    case = Case.objects.create(name="Benali")
    swapped = Person.objects.create(full_name="Amine BENALI", dob="1985-03-12", case=case)
    cousin = Person.objects.create(full_name="BENALI Amine", dob="1999-01-01")
    Person.objects.create(full_name="Zerrouki Lina")
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    found = matching.candidates(document, GOOD)
    assert [c.person for c in found] == [swapped, cousin]
    assert {"Same names in another order", "Same date of birth", "In the family typed on the phone"} <= set(found[0].reasons)
    assert found[1].warnings == ["Different date of birth"]
    sara.get(f"/documents/{document.pk}/approve/?seen={token_of(document)}")
    assert Person.objects.count() == 3 and Document.objects.get().person is None


def test_the_same_document_number_finds_a_person_whose_name_was_misread(make_document):
    person = Person.objects.create(full_name="COMPLETELY DIFFERENT")
    make_document(status="approved", confirmed=True, person=person)
    found = matching.candidates(make_document(case_note=""), GOOD)
    assert found[0].person == person and found[0].reasons[0] == "Same document number as an approved document"
    other_type = make_document("ID_CARD", case_note="", found={"document_number": "123456789"})
    assert matching.candidates(other_type, {"document_number": "123456789"}) == []


def test_attaching_fills_gaps_and_shows_differences(sara, make_document):
    from field.office.people import person_fingerprint
    person = Person.objects.create(full_name="Ben Ali Amine", dob="1985-03-21", case=Case.objects.create(name="Benali"))
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    html = sara.get(f"/documents/{document.pk}/approve/?seen={token_of(document)}").text
    assert "21/03/1985" in html and "12/03/1985" in html and "Use the passport spelling" in html
    assert approve(sara, document, person=person.pk, person_seen="old").status_code == 422
    approve(sara, document, person=person.pk, person_seen=person_fingerprint(person), replace=["full_name"])
    person.refresh_from_db()
    assert (person.full_name, str(person.dob), person.sex) == ("BENALI AMINE", "1985-03-21", "M")
    assert Document.objects.get().case == person.case


def test_someone_added_a_moment_ago_is_pointed_out(sara, make_document):
    document = make_document(confirmed=True, found=GOOD | OPTIONAL)
    Person.objects.create(full_name="BENALI Amine", dob="1985-03-12")
    response = approve(sara, document, shown="")
    assert response.status_code == 422 and "may be the same person" in response.text and Person.objects.count() == 1


def test_a_second_open_family_with_the_same_name_is_refused(sara, make_document):
    Case.objects.create(name="BÉNALI")
    response = approve(sara, make_document(confirmed=True, found=GOOD | OPTIONAL))
    assert response.status_code == 422 and Person.objects.count() == 0 and Case.objects.count() == 1


def test_papers_without_a_name_are_placed_through_the_family(sara, make_document):
    head = Person.objects.create(full_name="BENALI Amine", role="head", case=Case.objects.create(name="Benali"))
    found = matching.candidates(make_document("BANK_STATEMENT", found={}), {})
    assert [c.person for c in found] == [head] and "Has no bank statement yet" in found[0].reasons


# ─── Other decisions ──────────────────────────────────────────────────────────

def test_changing_the_type_reads_the_document_again(sara, make_document):
    document = make_document()
    sara.post(f"/documents/{document.pk}/type/", {"doc_type": "ID_CARD", "seen": token_of(document)})
    document.refresh_from_db()
    assert (document.doc_type, document.status) == ("ID_CARD", "reading") and Job.objects.get().key == f"read:{document.pk}"
    assert sara.post(f"/documents/{document.pk}/type/", {"doc_type": "NONSENSE"}).status_code == 404


def test_a_document_can_go_on_without_its_missing_page(sara, make_document):
    document = make_document(status="receiving", found={})
    Document.objects.update(page_count=3)
    sara.post(f"/documents/{document.pk}/read-again/", {"seen": token_of(document)})
    document.refresh_from_db()
    assert (document.page_count, document.status) == (1, "reading")


def test_rejecting_needs_a_reason_and_can_be_undone(sara, make_document):
    document = make_document()
    sara.post(f"/documents/{document.pk}/reject/", {"reason": " ", "seen": token_of(document)})
    assert Document.objects.get().status == "review"
    sara.post(f"/documents/{document.pk}/reject/", {"reason": "Blurred", "seen": "old"})
    assert Document.objects.get().status == "review"
    sara.post(f"/documents/{document.pk}/reject/", {"reason": "Blurred", "seen": token_of(document)})
    document.refresh_from_db()
    assert (document.status, document.note, document.reviewed_by.username) == ("rejected", "Blurred", "sara")
    sara.post(f"/documents/{document.pk}/reopen/", {"seen": token_of(document)})
    document.refresh_from_db()
    assert (document.status, document.note, document.reviewed_by) == ("review", "", None)


def test_next_skips_what_a_colleague_has_open(sara, make_user, make_document):
    first, second = make_document(), make_document()
    assert sara.get("/next/").headers["Location"] == f"/documents/{first.pk}/"
    assert sara.get(f"/next/?after={first.pk}").headers["Location"] == f"/documents/{second.pk}/"
    assert sara.get(f"/next/?after={second.pk}").headers["Location"] == f"/documents/{first.pk}/"
    assert sara.get("/next/?after=junk").headers["Location"] == f"/documents/{first.pk}/"
    sara.get(f"/documents/{first.pk}/")
    sara.force_login(make_user("yacine", "reviewer"))
    assert sara.get("/next/").headers["Location"] == f"/documents/{second.pk}/"
    assert "sara also opened this document" in sara.get(f"/documents/{first.pk}/").text
    cache.clear()


# ─── Photos ───────────────────────────────────────────────────────────────────

def test_a_photo_is_never_kept_by_the_browser_and_logged_once_per_page(sara, make_document, jpeg, tmp_path):
    document = make_document(pages=2)
    html = sara.get(f"/documents/{document.pk}/").text
    links = [part.split('"')[0].replace("&amp;", "&") for part in html.split('<img src="')[1:]]
    assert len(links) == 2
    for link in links:
        response = sara.get(link)
        assert response.content == jpeg and response.headers["Content-Type"] == "image/jpeg"
        assert response.headers["Cache-Control"] == "no-store" and response.headers["X-Content-Type-Options"] == "nosniff"
    assert AuditEntry.objects.filter(action="document.viewed", object_id=str(document.pk)).count() == 1
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and jpeg in p.read_bytes()], "never on disk in the clear"


def test_a_photo_opened_without_its_page_is_logged_too(sara, make_user, make_document):
    document = make_document()
    link = sara.get(f"/documents/{document.pk}/").text.split('<img src="')[1].split('"')[0]
    sara.force_login(make_user("yacine", "reviewer"))
    assert sara.get(link).status_code == 200, "a copied link works for a colleague"
    assert list(AuditEntry.objects.filter(action="document.viewed").values_list("actor", flat=True)) == ["sara", "yacine"]


def test_a_missing_or_damaged_photo_does_not_break_the_page(sara, make_document):
    document = make_document(pages=2)
    first, second = document.pages.order_by("page")
    sealing.capture_path(first.pk).unlink()
    sealing.capture_path(second.pk).write_bytes(b"damaged")
    html = sara.get(f"/documents/{document.pk}/").text
    assert "missing from the hub" in html
    for capture in (first, second):
        response = sara.get(f"/photos/{capture.pk}/")
        assert response.status_code == 404 and response.headers["Cache-Control"] == "no-store"


def test_a_photo_that_was_not_filed_is_visible_and_can_be_placed(sara, make_user, jpeg):
    from field.models import Device
    device = Device.objects.create(user=make_user("amine"), name="A", public_key="x")
    pk, lost = uuid.uuid7(), uuid.uuid7()
    Capture.objects.create(pk=pk, device=device, sha256="0" * 64, size=1, error="Page 1 was already received.")
    Capture.objects.create(pk=lost, device=device, sha256="0" * 64, size=1, error="This photo could not be opened.")
    sealing.store(pk, sealing.seal({"capture_id": str(pk), "document_id": str(uuid.uuid7()), "page": 1, "page_count": 1,
                                    "doc_type": "ID_CARD", "case_note": "Benali"}, jpeg))
    html = sara.get("/").text
    assert "Page 1 was already received." in html and "This photo could not be opened." in html
    assert "Benali" in sara.get(f"/unfiled/{pk}/").text and sara.get(f"/unfiled/{lost}/").status_code == 200
    sara.post(f"/unfiled/{pk}/", {"doc_type": "PASSPORT"})
    document = Document.objects.get()
    assert (document.doc_type, document.status, document.case_note, document.captured_by.username) == (
        "PASSPORT", "reading", "Benali", "amine")
    assert Capture.objects.get(pk=pk).error == ""
    sara.post(f"/unfiled/{lost}/")
    assert Job.objects.get(key=f"open:{lost}").state == "queued" and Capture.objects.get(pk=lost).error == ""


# ─── Inbox ────────────────────────────────────────────────────────────────────

def test_the_inbox_puts_work_first_and_finds_names(sara, make_document):
    waiting = make_document(status="receiving", found={}, case_note="Zerrouki")
    review = make_document(found=GOOD | {"surname": "HADDAD", "given_names": "Zoé"})
    done = make_document(status="approved", found={"surname": "CHERIF"}, case_note="")
    html = sara.get("/").text
    assert html.index(str(review.pk)) < html.index(str(waiting.pk)) and str(done.pk) not in html
    assert str(done.pk) in sara.get("/?status=approved").text and str(review.pk) not in sara.get("/?status=approved").text
    for query, hits in {"haddad": review, "ZOÉ haddad": review, "zerrouki": waiting, "cherif": done, "123456789": review}.items():
        assert str(hits.pk) in sara.get("/", {"q": query}).text, query
    assert "Nothing matches" in sara.get("/?q=haddad+zerrouki").text
    assert "Nothing matches" in sara.get("/?type=BANK_STATEMENT").text


def test_long_lists_do_not_ask_the_database_once_per_row(sara, make_document, django_assert_max_num_queries):
    person = Person.objects.create(full_name="BENALI Amine", case=Case.objects.create(name="Benali"))
    for _ in range(3):
        make_document(person=person)
    sara.get("/")
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    with CaptureQueriesContext(connection) as few:
        sara.get("/")
    for n in range(20):
        make_document(person=person)
        Person.objects.create(full_name=f"PERSON {n}", case=Case.objects.create(name=f"Family {n}"))
    with django_assert_max_num_queries(len(few)):
        sara.get("/")
    for path in ("/people/", "/families/"):
        with django_assert_max_num_queries(12):
            sara.get(path)


def test_no_contents_in_the_access_log(sara, make_document):
    document = make_document(found=GOOD | OPTIONAL)
    for name, value in {"surname": "BENALLI", "dob": "12/03/1986"}.items():
        save(sara, document, name, value)
    document.fields.update(confirmed_at=timezone.now())
    approve(sara, document)
    log = json.dumps(list(AuditEntry.objects.values("detail", "object_id", "action")))
    assert not [word for word in ("BENAL", "AMINE", "1986", "123456789", "Benali") if word in log]
