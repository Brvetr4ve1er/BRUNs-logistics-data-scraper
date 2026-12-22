"""The real Caddyfile in front of the real serve.py. Needs a `caddy` with the
Cloudflare plugin on PATH (hub/deploy/caddy); skipped without one."""
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pytest

HUB = Path(__file__).resolve().parent.parent
CADDY = shutil.which("caddy")
HOST = "hub.example.com"
LIMIT = 20 * 1024 * 1024
pytestmark = pytest.mark.skipif(not CADDY, reason="no caddy on PATH")

# serve.py unchanged, except for its port and one extra page that shows what arrived.
RUN_SERVER = """
import json, runpy, sys, waitress
sys.path[:0] = [".", ".."]
real = waitress.serve
def serve(app, **options):
    def shown(environ, start):
        if environ["PATH_INFO"] != "/shown":
            return app(environ, start)
        body = json.dumps({k: str(v) for k, v in environ.items()} | {"length": len(environ["wsgi.input"].read())})
        start("200 OK", [("Content-Type", "application/json")])
        return [body.encode()]
    real(shown, **{**options, "listen": "127.0.0.1:" + sys.argv[1]})
waitress.serve = serve
runpy.run_path("serve.py", run_name="__main__")
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(port: int) -> None:
    for _ in range(100):
        try:
            return socket.create_connection(("127.0.0.1", port), 1).close()
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"nothing listens on {port}")


class Visitor(http.client.HTTPSConnection):
    """Looks for HOST on this machine. Comes from 127.0.0.2, to tell the visitor from the proxy."""

    def connect(self):
        raw = socket.create_connection(("127.0.0.1", self.port), 60, source_address=("127.0.0.2", 0))
        self.sock = ssl._create_unverified_context().wrap_socket(raw, server_hostname=HOST)


class Site:
    def request(self, method, path, body=None, headers=None):
        connection = Visitor(HOST, self.port)
        connection.request(method, path, body, {"Host": HOST, **(headers or {})})
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        return response, text


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    folder = tmp_path_factory.mktemp("proxy")
    site, web = Site(), free_port()
    site.port = free_port()
    text = (HUB / "deploy" / "Caddyfile").read_text()
    text, certificates = re.subn(r"# begin certificate.*# end certificate", "tls internal", text, flags=re.S)
    assert certificates == 1 and "127.0.0.1:8000" in text
    text = text.replace("127.0.0.1:8000", f"127.0.0.1:{web}").replace(
        "admin off", f"admin off\n\thttps_port {site.port}\n\tskip_install_trust", 1)
    (folder / "Caddyfile").write_text(text)
    site.log = folder / "caddy.log"
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "hubsite.settings", "HUB_DEV": "", "HUB_HOST": HOST,
           "HUB_DATA": str(folder / "data"), "CADDY_STORAGE": str(folder / "certificates")}
    subprocess.run([sys.executable, "manage.py", "migrate", "-v0"], cwd=HUB, env=env, check=True)
    with open(site.log, "w") as log:
        site.server = subprocess.Popen([sys.executable, "-c", RUN_SERVER, str(web)], cwd=HUB, env=env,
                                       stdout=log, stderr=log)
        site.caddy = subprocess.Popen([CADDY, "run", "--config", str(folder / "Caddyfile"), "--adapter", "caddyfile"],
                                      env=env, stdout=log, stderr=log)
    try:
        wait_for(web)
        wait_for(site.port)
        yield site
    finally:
        for process in (site.caddy, site.server):
            process.terminate()
            process.wait(10)


def test_login_page_arrives_over_https(site):
    response, text = site.request("GET", "/login/")
    assert response.status == 200 and "password" in text
    assert "max-age=31536000" in response.headers["Strict-Transport-Security"]
    assert "__Host-csrf=" in response.headers["Set-Cookie"] and "Secure" in response.headers["Set-Cookie"]


def test_a_visitor_cannot_fake_its_address_or_https(site):
    _, text = site.request("GET", "/shown", headers={
        "X-Forwarded-For": "6.6.6.6, 127.0.0.1", "X-Forwarded-Proto": "http", "X-Forwarded-Host": "evil.example",
        "Forwarded": "for=6.6.6.6;proto=http", "X-Real-IP": "6.6.6.6", "X-Forwarded-Port": "80"})
    seen = json.loads(text)
    assert seen["REMOTE_ADDR"] == "127.0.0.2" and seen["wsgi.url_scheme"] == "https"
    assert seen["HTTP_HOST"] == HOST
    assert "6.6.6.6" not in text and "evil" not in text


def test_upload_size_limit(site):
    response, text = site.request("PUT", "/shown", b"x" * (LIMIT - 1))
    assert response.status == 200 and json.loads(text)["length"] == LIMIT - 1
    response, _ = site.request("PUT", "/shown", b"", {"Content-Length": str(LIMIT + 1)})
    assert response.status == 413, "refused before the photo is sent"


def test_a_slow_upload_is_not_cut_off(site):
    def slowly():
        for _ in range(12):
            time.sleep(1)
            yield b"x" * 1000
    response, text = site.request("PUT", "/shown", slowly(), {"Content-Length": "12000"})
    assert response.status == 200 and json.loads(text)["length"] == 12000


def test_other_host_names_are_not_served(site):
    context = ssl._create_unverified_context()
    with socket.create_connection(("127.0.0.1", site.port)) as raw, pytest.raises(ssl.SSLError):
        context.wrap_socket(raw, server_hostname="other.example.com")


def test_logs_hold_no_personal_data(site):  # last: it stops the web program
    site.request("GET", "/login/?q=Benali-ok", headers={"User-Agent": "phone-of-amine"})
    site.server.terminate()
    site.server.wait(10)
    response, _ = site.request("GET", "/?q=Benali&passport=123456789", headers={
        "Cookie": "__Host-session=topsecret", "User-Agent": "phone-of-amine", "Authorization": "Device abc"})
    assert response.status == 502
    time.sleep(0.5)
    log = site.log.read_text()
    assert "502" in log, "the failure itself must be logged"
    for private in ("Benali", "123456789", "topsecret", "phone-of-amine", "127.0.0.2", "Device abc"):
        assert private not in log
