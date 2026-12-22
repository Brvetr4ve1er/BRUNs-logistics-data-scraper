"""Who gets into the office pages."""
import time

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

PASSWORD = "correct horse battery staple"
PUBLIC = ("api/v1/", "m/", "login/", "admin/login/", "admin/jsi18n")


def test_every_page_needs_a_login():
    """A new page is private unless someone deliberately opts it out."""
    def walk(patterns, prefix=""):
        for p in patterns:
            path = prefix + str(p.pattern)
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, path)
            elif isinstance(p, URLPattern):
                yield path, p.callback
    open_pages = [path for path, view in walk(get_resolver().url_patterns)
                  if not getattr(view, "login_required", True) and not path.startswith(PUBLIC)]
    assert open_pages == []


def test_visitors_are_sent_to_login(client, db):
    assert client.get("/").headers["Location"].startswith("/login/")


@pytest.mark.parametrize("role, status", [("field", 403), ("reviewer", 200), ("admin", 200)])
def test_field_staff_cannot_open_the_inbox(client, make_user, role, status):
    client.force_login(make_user(role=role))
    assert client.get("/").status_code == status


def test_password_guessing_is_slowed_down(client, make_user):
    make_user()
    for _ in range(8):
        assert client.post("/login/", {"username": "amine", "password": "x"}).status_code == 200
    assert client.post("/login/", {"username": "Amine", "password": PASSWORD}).status_code == 429


def test_idle_and_old_sessions_end(client, make_user, settings):
    client.login(username=make_user(role="reviewer").username, password=PASSWORD)
    assert client.get("/").status_code == 200
    session = client.session
    session["seen"] = int(time.time()) - settings.SESSION_IDLE_SECONDS - 1
    session.save()
    assert client.get("/").status_code == 302


def test_forms_need_a_csrf_token(make_user):
    from django.test import Client
    strict = Client(enforce_csrf_checks=True)
    assert strict.post("/login/", {"username": "a", "password": "b"}).status_code == 403


def test_pages_forbid_outside_scripts(client, db):
    csp = client.get("/login/").headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp


def test_field_staff_are_told_why_and_can_sign_out(client, make_user):
    client.force_login(make_user())
    page = client.get("/")
    assert page.status_code == 403 and b"reviewer account" in page.content and b"Sign out" in page.content


def test_role_alone_decides_who_manages_accounts(client, make_user):
    from field.models import AuditEntry, User
    boss = make_user("boss", role="admin")
    client.force_login(boss)
    form = {"username": "sara", "role": "reviewer", "usable_password": "true", "password1": PASSWORD, "password2": PASSWORD}
    assert client.post("/admin/field/user/add/", form).status_code == 302
    sara = User.objects.get(username="sara")
    assert sara.can_review and not sara.is_staff
    assert AuditEntry.objects.filter(action="account.created", object_id=str(sara.pk)).exists()
    assert client.get(f"/admin/field/user/{sara.pk}/delete/").status_code == 403
    boss.role = "reviewer"
    boss.save()
    assert client.get("/admin/field/user/").status_code == 302, "no longer an administrator"


def test_first_account_from_the_command_line_is_an_admin(db):
    from field.models import User
    assert User.objects.create_superuser("first", password=PASSWORD).is_hub_admin
