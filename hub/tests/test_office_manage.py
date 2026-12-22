"""Families, people, phones, export, deletion, purge, and who may open what."""
import csv
import io
import os
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import transaction
from django.urls import URLPattern, reverse
from django.utils import timezone

from field import records, sealing
from field.models import AuditEntry, Capture, Case, Device, Document, EnrolmentCode, FieldValue, Job, Person, User
from field.office import checklist, export, urls
from field.office.people import person_fingerprint

from .test_office_review import make_document  # noqa: F401 - fixture


@pytest.fixture
def admin(client, make_user):
    client.force_login(make_user("karima", "admin"))
    session = client.session
    session["password_at"] = int(time.time())
    session.save()
    return client


@pytest.fixture
def family(make_document):  # noqa: F811
    case = Case.objects.create(name="Benali")
    head = Person.objects.create(full_name="BENALI Amine", role="head", case=case)
    child = Person.objects.create(full_name="BENALI Lina", role="child", case=case)
    documents = [make_document(kind, status="approved", found={}, person=head, case=case, reviewed_at=timezone.now())
                 for kind in ("PASSPORT", "BIRTH_CERTIFICATE", "PROOF_OF_ADDRESS", "BANK_STATEMENT")]
    return case, head, child, documents


# ─── Who may open what ────────────────────────────────────────────────────────

ADMIN_ONLY = {"delete-document", "delete-unfiled", "delete-person", "delete-case", "merge", "phones", "new-code", "revoke",
              "export", "system"}
FRESH_PASSWORD = ADMIN_ONLY - {"phones", "system"}
ANY_ACCOUNT = {"confirm-password"}
POST_ONLY = {"field", "change-type", "read-again", "reject", "reopen", "case-status", "add-person", "case-person"}


def test_every_page_checks_the_role(client, make_user, make_document):  # noqa: F811
    document = make_document()
    loose = Capture.objects.create(pk=uuid.uuid7(), sha256="0" * 64, size=1, error="x")
    case = Case.objects.create(name="A")
    person, twin = Person.objects.create(full_name="A", case=case), Person.objects.create(full_name="B")
    device = Device.objects.create(user=make_user("amine"), name="A", public_key="x")
    args = {"unfiled": [loose.pk], "delete-unfiled": [loose.pk], "photo": [document.pages.get().pk], "person": [person.pk],
            "delete-person": [person.pk], "merge": [person.pk, twin.pk], "case": [case.pk], "case-status": [case.pk],
            "add-person": [case.pk], "case-person": [case.pk, person.pk], "delete-case": [case.pk], "revoke": [device.pk],
            "field": [document.pk, "surname"]}
    accounts = {"field": make_user("omar"), "reviewer": make_user("sara", "reviewer"), "admin": make_user("karima", "admin")}
    names = [p.name for p in urls.urlpatterns if isinstance(p, URLPattern)]
    assert ADMIN_ONLY | POST_ONLY | ANY_ACCOUNT <= set(names)
    for role, account in accounts.items():
        client.force_login(account)  # has not typed the password recently
        for name in names:
            path = reverse(f"office:{name}", args=args.get(name) or ([document.pk] if "<uuid:pk>" in str(
                next(p for p in urls.urlpatterns if p.name == name).pattern) else []))
            allowed = name in ANY_ACCOUNT or role == "admin" or role == "reviewer" and name not in ADMIN_ONLY
            for method in (client.get, client.post):
                response = method(path)
                if not allowed:
                    assert response.status_code == 403, (role, name)
                elif name in FRESH_PASSWORD:
                    assert response.headers["Location"].startswith("/confirm-password/"), name
                else:
                    assert response.status_code in (200, 302, 404, 405, 409, 422), (role, name)
            if allowed and name in POST_ONLY:
                assert client.get(path).status_code == 405, name
    client.logout()
    assert client.get(reverse("office:photo", args=args["photo"])).headers["Location"].startswith("/login/")
    assert Document.objects.count() == 1 and Case.objects.count() == 1 and Person.objects.count() == 2


# ─── Families ─────────────────────────────────────────────────────────────────

def test_the_checklist_counts_only_approved_documents_of_that_person(family, make_document):  # noqa: F811
    case, head, child, documents = family
    make_document(status="review", person=child, case=case)
    found = checklist.for_cases([case.pk])[case.pk]
    assert [m.person for m in found.members] == [head, child]
    assert found.members[0].missing == [] and found.members[1].missing == ["Passport", "Birth certificate"]
    assert (found.done, found.total, found.complete) == (4, 6, False)
    assert not checklist.Checklist().complete, "an empty family is not ready"


def test_ready_waits_for_the_last_document(admin, family, make_document):  # noqa: F811
    case, _, child, _ = family

    def move(to, seen="collecting"):
        admin.post(f"/families/{case.pk}/status/", {"status": to, "seen": seen})
        case.refresh_from_db()
        return case.status
    assert move("ready") == "collecting" and move("submitted") == "collecting"
    for kind in ("PASSPORT", "BIRTH_CERTIFICATE"):
        make_document(kind, status="approved", found={}, person=child, case=case)
    assert move("ready", seen="submitted") == "collecting", "someone else changed it first"
    assert move("ready") == "ready"
    assert move("closed", "ready") == "closed" and case.closed_at
    assert move("collecting", "closed") == "collecting" and case.closed_at is None
    assert AuditEntry.objects.filter(action="case.status").count() == 3


def test_a_ready_family_that_loses_a_document_says_so(admin, family):
    case, _, _, documents = family
    Case.objects.update(status="ready")
    assert "required document is missing now" in admin.get(f"/families/{case.pk}/").text


def test_people_move_between_families_with_their_documents(admin, family):
    case, head, _, documents = family
    other = Case.objects.create(name="Haddad")
    assert "BENALI Amine" in admin.get(f"/families/{other.pk}/?q=amine").text
    admin.post(f"/families/{other.pk}/people/", {"person": head.pk, "role": "spouse"})
    head.refresh_from_db()
    assert (head.case, head.role) == (other, "spouse")
    assert set(Document.objects.filter(person=head).values_list("case", flat=True)) == {other.pk}
    admin.post(f"/families/{other.pk}/people/{head.pk}/", {"action": "remove"})
    head.refresh_from_db()
    assert head.case is None and Document.objects.filter(person=head, case=None).count() == 4
    admin.post(f"/families/{other.pk}/people/", {"full_name": "HADDAD Omar", "role": "child"})
    admin.post(f"/families/{other.pk}/people/", {"full_name": "HADDAD Sami", "role": ""})
    assert [p.full_name for p in other.people.all()] == ["HADDAD Omar"]


def test_creating_and_renaming_a_family(admin):
    assert admin.post("/families/", {"name": " Benali "}).status_code == 302
    assert admin.post("/families/", {"name": "BENALI"}).status_code == 422
    case = Case.objects.get()
    admin.post(f"/families/{case.pk}/", {"name": "Benali (Oran)", "seen": "Other"})
    assert Case.objects.get().name == "Benali"
    admin.post(f"/families/{case.pk}/", {"name": "Benali (Oran)", "seen": "Benali"})
    assert Case.objects.get().name == "Benali (Oran)"


# ─── People ───────────────────────────────────────────────────────────────────

def test_editing_a_person_checks_values_and_newer_changes(admin):
    person = Person.objects.create(full_name="BENALI Amine")
    good = {"full_name": "BENALI AMINE", "dob": "12/03/1985", "sex": "m", "nationality": "dza", "full_name_ar": "بن علي أمين"}
    assert admin.post(f"/people/{person.pk}/", good | {"seen": "old"}).status_code == 409
    response = admin.post(f"/people/{person.pk}/", good | {"dob": "12/13/1985", "seen": person_fingerprint(person)})
    assert response.status_code == 422 and 'value="12/13/1985"' in response.text
    assert admin.post(f"/people/{person.pk}/", good | {"seen": person_fingerprint(person)}).status_code == 302
    person.refresh_from_db()
    assert (str(person.dob), person.sex, person.nationality, person.normalized_name) == ("1985-03-12", "M", "DZA", "BENALI AMINE")


def test_merging_keeps_every_document_and_the_passport_spelling(admin, family, make_document):  # noqa: F811
    case, head, _, _ = family
    twin = Person.objects.create(full_name="Benali Amin", dob="1985-03-12", sex="M")
    extra = make_document("ID_CARD", status="approved", person=twin)
    path = f"/people/{twin.pk}/merge/{head.pk}/"
    page = admin.get(path)
    assert page.status_code == 200 and 'name="full_name" value="theirs" checked' in page.text, "the passport is on the other record"
    admin.post(path, {"seen": "old", "full_name": "theirs"})
    assert Person.objects.filter(pk=head.pk).exists()
    seen = page.text.split('name="seen" value="')[1].split('"')[0]
    assert admin.post(path, {"seen": seen, "full_name": "theirs"}).status_code == 302
    twin.refresh_from_db()
    assert (twin.full_name, str(twin.dob), twin.case) == ("BENALI Amine", "1985-03-12", case)
    assert twin.documents.count() == 5 and not Person.objects.filter(pk=head.pk).exists()
    extra.refresh_from_db()
    assert extra.case == case and AuditEntry.objects.get(action="person.merged").detail["documents"] == 4
    assert admin.get(f"/people/{twin.pk}/merge/{twin.pk}/").status_code == 404


# ─── Phones ───────────────────────────────────────────────────────────────────

def test_a_new_code_is_shown_once_and_works(admin, make_user):
    from .conftest import Phone
    user = make_user("amine")
    page = admin.post("/phones/new/", {"user": user.pk})
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    code = page.text.split('class="code mono">')[1].split("<")[0]
    assert "data:image/svg+xml" in page.text and "data-expires" in page.text and sealing.key_id() in page.text
    assert code not in admin.get("/phones/new/").text and code not in str(EnrolmentCode.objects.values())
    phone = Phone(admin)
    assert phone.enrol(code).status_code == 200
    assert "Test phone" in admin.get("/phones/").text
    admin.post(f"/phones/{phone.id}/revoke/")
    assert phone.get("/api/v1/captures").status_code == 401
    assert AuditEntry.objects.filter(action="phone.revoked").count() == 1


def test_the_qr_code_holds_the_link_the_phone_expects(admin, make_user, monkeypatch):
    from field.office import phones
    seen = []
    real = phones.segno.make
    monkeypatch.setattr(phones.segno, "make", lambda text, **k: seen.append(text) or real(text, **k))
    page = admin.post("/phones/new/", {"user": make_user("amine").pk})
    code = page.text.split('class="code mono">')[1].split("<")[0]
    assert seen == [f"http://localhost:8000/m/#enrol={code}&key={sealing.key_id()}"]


# ─── Export ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value, written", [
    ("=1+1", "'=1+1"), ("+213", "'+213"), ("-5", "'-5"), ("@SUM(A1)", "'@SUM(A1)"), ("  =1", "'  =1"), ("\t=1", "'\t=1"),
    ("\uff1d1", "'\uff1d1"), ("0123", "'0123"), ("109850312000000001", "'109850312000000001"), ("123456789", "123456789"),
    ("BENALI", "BENALI"), ("", ""), (None, "")])
def test_excel_can_neither_run_nor_round_a_value(value, written):
    assert export.safe(value) == written


def test_export_is_readable_by_excel_and_logged(admin, family, make_document):  # noqa: F811
    case, head, child, _ = family
    Person.objects.filter(pk=head.pk).update(full_name='=HYPERLINK("http://x","y")')
    make_document(status="approved", person=head, case=case, reviewed_at=timezone.now())
    make_document(status="review", person=Person.objects.create(full_name="NOT APPROVED"))
    response = admin.post("/export/", {"separator": "comma"})
    assert response.content.startswith(b"\xef\xbb\xbf") and "attachment" in response.headers["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["Name"].startswith("'=HYPERLINK")
    assert (rows[0]["Passport number"], rows[0]["Passport expires"], rows[0]["Missing documents"]) == ("123456789", "2031-05-01", "")
    assert AuditEntry.objects.get(action="export").detail == {"rows": 1}
    response = admin.post("/export/", {"case": case.pk})
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert [r["Role"] for r in rows] == ["Head of family", "Child"] and rows[1]["Missing documents"] == "Passport, Birth certificate"
    assert "Benali" not in response.headers["Content-Disposition"]
    assert AuditEntry.objects.filter(action="export").last().object_id == str(case.pk)


# ─── Deletion ─────────────────────────────────────────────────────────────────

def files():
    from django.conf import settings
    return [p for p in (settings.DATA_DIR / "captures").rglob("*") if p.is_file()]


def test_deleting_a_document_leaves_nothing(admin, make_document):  # noqa: F811
    document, other = make_document(pages=2), make_document()
    for capture in document.pages.all():
        Job.objects.create(key=f"open:{capture.pk}", kind="open")
    Job.objects.create(key=f"read:{document.pk}", kind="read")
    assert admin.get(f"/documents/{document.pk}/delete/").status_code == 200 and Document.objects.count() == 2
    assert admin.post(f"/documents/{document.pk}/delete/").status_code == 302
    assert list(Document.objects.all()) == [other] and Capture.objects.count() == len(files()) == 1
    assert not Job.objects.exists() and FieldValue.objects.exclude(document=other).count() == 0
    assert AuditEntry.objects.get(action="document.deleted").detail == {"photos": 2}


def test_deleting_a_family_takes_people_and_all_documents(admin, family, make_document):  # noqa: F811
    case, head, _, _ = family
    make_document(person=head)  # attached to the person, not to the family
    keep = make_document()
    admin.post(f"/families/{case.pk}/delete/")
    assert not Case.objects.exists() and not Person.objects.exists()
    assert list(Document.objects.all()) == [keep] and len(files()) == 1
    assert AuditEntry.objects.get(action="case.deleted").detail == {"people": 2, "documents": 5, "photos": 5}


@pytest.mark.parametrize("dies_at", [0, 1, 2])
def test_a_crash_while_deleting_leaves_no_photo_without_a_row(admin, make_document, monkeypatch, dies_at):  # noqa: F811
    document = make_document(pages=2)
    unlink, calls = Path.unlink, []

    def dying(path, **kwargs):
        calls.append(path)
        if len(calls) == dies_at + 1:
            raise KeyboardInterrupt  # like a killed process: nothing after this line runs
        unlink(path, **kwargs)
    monkeypatch.setattr(Path, "unlink", dying)
    if dies_at == 2:  # both photos are gone, and it dies before the commit
        monkeypatch.setattr(AuditEntry, "record", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        records.delete_document(document)
    monkeypatch.undo()
    from django.conf import settings
    assert len(files()) == 2 - dies_at
    assert {p.stem for p in files()} <= {str(pk) for pk in Capture.objects.values_list("pk", flat=True)}
    assert Document.objects.exists() and settings.DATA_DIR
    assert admin.get(f"/documents/{document.pk}/").status_code == 200 and admin.get("/").status_code == 200
    records.delete_document(document)
    assert not files() and not Document.objects.exists()


def test_a_photo_in_use_is_reported_and_nothing_is_lost_from_the_list(admin, make_document, monkeypatch):  # noqa: F811
    document = make_document()

    def locked(path, **kwargs):
        raise PermissionError("in use")
    monkeypatch.setattr(Path, "unlink", locked)
    response = admin.post(f"/documents/{document.pk}/delete/", follow=True)
    assert "another program is using it" in response.text and Document.objects.exists() and len(files()) == 1


def test_a_photo_without_a_document_and_a_person_can_be_deleted(admin, family, jpeg):
    pk = uuid.uuid7()
    Capture.objects.create(pk=pk, sha256="0" * 64, size=1, error="x")
    sealing.store(pk, b"sealed")
    admin.post(f"/unfiled/{pk}/delete/")
    assert not Capture.objects.filter(pk=pk).exists() and not sealing.capture_path(pk).exists()
    admin.post(f"/people/{family[1].pk}/delete/")
    assert not files() and list(Person.objects.all()) == [family[2]]


# ─── Purge ────────────────────────────────────────────────────────────────────

def purge(*args):
    out, err = io.StringIO(), io.StringIO()
    call_command("purge", *args, stdout=out, stderr=err)
    return out.getvalue() + err.getvalue()


def age(path, days=2):
    old = time.time() - days * 86400
    os.utime(path, (old, old))


@pytest.fixture
def leftovers(settings):
    """A stray photo and a temporary file, each old and new."""
    found = {}
    for kind in ("old", "new"):
        pk = uuid.uuid7()
        sealing.store(pk, b"sealed")
        found[f"{kind} stray"] = sealing.capture_path(pk)
        found[f"{kind} temporary"] = sealing.capture_path(pk).parent / f".tmp-{kind}"
        found[f"{kind} temporary"].write_bytes(b"x")
    for name, path in found.items():
        if name.startswith("old"):
            age(path)
    return found


def test_purge_removes_expired_families_and_old_leftovers_only(family, leftovers, settings):
    case, _, _, documents = family
    for path in files():
        if path.suffix == ".age" and path not in leftovers.values():
            age(path)  # old, but known to the database
    recent = Case.objects.create(name="Recent", status="closed", closed_at=timezone.now() - timedelta(days=10))
    Case.objects.filter(pk=case.pk).update(status="closed", closed_at=timezone.now() - timedelta(days=40))

    settings.RETENTION_DAYS = 0
    purge()
    assert Case.objects.count() == 2 and Document.objects.count() == 4, "0 days means: keep families for ever"
    assert {n for n, p in leftovers.items() if p.exists()} == {"new stray", "new temporary"}

    settings.RETENTION_DAYS = 30
    before = (len(files()), AuditEntry.objects.count())
    assert f"Would delete family {case.pk}" in purge("--dry-run")
    assert (len(files()), AuditEntry.objects.count()) == before and Case.objects.count() == 2
    purge()
    assert list(Case.objects.all()) == [recent] and not Document.objects.exists() and len(files()) == 2
    assert AuditEntry.objects.get(action="case.deleted").actor == "system"


def test_purge_dry_run_keeps_leftovers(db, leftovers):
    assert "Would delete 1 temporary files and 1 stray photos" in purge("--dry-run")
    assert all(p.exists() for p in leftovers.values())


def test_purge_suspects_a_restored_database_instead_of_deleting_everything(db):
    paths = []
    for _ in range(21):
        pk = uuid.uuid7()
        sealing.store(pk, b"sealed")
        age(sealing.capture_path(pk))
        paths.append(sealing.capture_path(pk))
    assert "older database was restored" in purge() and all(p.exists() for p in paths)
    purge("--all-strays")
    assert not any(p.exists() for p in paths)


# ─── System page ──────────────────────────────────────────────────────────────

def test_the_system_page_shows_trouble_without_quoting_documents(admin):
    assert "Intact" in admin.get("/system/").text
    Job.objects.create(key="a", kind="read", state="failed", error="Traceback\nReadError: BENALI AMINE",
                       payload={"document": str(uuid.uuid4())})
    Job.objects.create(key="b", kind="read", run_after=timezone.now() - timedelta(minutes=10))
    with transaction.atomic():
        entry = AuditEntry(at=timezone.now(), actor="x", action="forged", prev_hash="1", hash="2")
        entry.save()
    html = admin.get("/system/").text
    assert "The worker has probably stopped" in html and "ReadError" in html and "BENALI" not in html
    assert f"does not add up from entry {entry.pk}" in html


def test_only_admins_see_the_admin_menu(client, make_user):
    client.force_login(make_user("sara", "reviewer"))
    assert "/system/" not in client.get("/").text
    User.objects.filter(username="sara").update(role="admin")
    assert "/system/" in client.get("/").text
