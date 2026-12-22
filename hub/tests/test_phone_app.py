"""The phone app's own pages: open to anyone, strict about scripts, complete offline."""
import json
import re

import pytest

from field.phone import views

PAGES = {"/m/": "text/html", "/m/sw.js": "text/javascript", "/m/manifest.webmanifest": "application/manifest+json"}


def offline_files(client) -> list[str]:
    script = client.get("/m/sw.js").content.decode()
    return json.loads(re.search(r"^const FILES = (.*);$", script, re.M)[1])


@pytest.mark.parametrize("path, content_type", PAGES.items())
def test_pages_need_no_login_and_are_always_fresh(client, db, path, content_type):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith(content_type)
    assert "no-cache" in response.headers["Cache-Control"]
    assert client.post(path).status_code == 405


def test_strict_csp_is_unchanged_and_the_page_obeys_it(client, db):
    response = client.get("/m/")
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'self';" in csp and "style-src 'self';" in csp and "unsafe" not in csp
    html = response.content.decode()
    assert re.findall(r"<script(?![^>]*\ssrc=)", html) == []
    assert not re.search(r"<style|\sstyle=|\son\w+=", html)
    assert set(re.findall(r'(?:src|href)="(.)', html)) == {"/"}


def test_scripts_need_nothing_the_csp_forbids():
    for path in views._static_files():
        if path.suffix == ".js":
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"\beval\(|new Function|WebAssembly|innerHTML|setAttribute\(\"style\"", text), path.name
            assert not re.search(r"https?://", text), path.name


def test_service_worker_stays_inside_the_app_and_off_the_api(client, db):
    response = client.get("/m/sw.js")
    assert "Service-Worker-Allowed" not in response.headers  # so its scope is /m/ at most
    files = offline_files(client)
    assert "/m/" in files and "/static/phone/app.js" in files and "/static/phone/age.js" in files
    assert all(f.startswith(("/m/", "/static/phone/")) for f in files)


def test_every_offline_file_exists_and_every_import_is_offline(client, db):
    files = offline_files(client)
    for path in files:
        assert client.get(path).status_code == 200, path
    for script in views._static_files():
        if script.suffix == ".js" and script.name != "age.js":
            for name in re.findall(r'from "\./([^"]+)"', script.read_text(encoding="utf-8")):
                assert f"/static/phone/{name}" in files, f"{script.name} imports {name}"
    icons = [icon["src"] for icon in client.get("/m/manifest.webmanifest").json()["icons"]]
    assert icons and set(icons) <= set(files)


def test_version_follows_the_contents(client, db, tmp_path, monkeypatch):
    (tmp_path / "phone").mkdir()
    script = tmp_path / "phone" / "app.js"
    monkeypatch.setattr(views, "STATIC", tmp_path)
    script.write_text("one")
    first = client.get("/m/sw.js").content
    assert client.get("/m/sw.js").content == first
    script.write_text("two")
    assert client.get("/m/sw.js").content != first


def test_manifest_installs_as_an_app(client, db):
    manifest = client.get("/m/manifest.webmanifest").json()
    assert (manifest["start_url"], manifest["scope"], manifest["display"]) == ("/m/", "/m/", "standalone")
    assert {icon["sizes"] for icon in manifest["icons"]} >= {"192x192", "512x512"}
