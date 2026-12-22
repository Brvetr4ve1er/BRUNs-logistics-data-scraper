"""Backup, restore and health checks, run as real processes on real files."""
import json
import os
import re
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management import CommandError, call_command
from django.utils import timezone

from field import ops, sealing
from field.models import AuditEntry, Capture, Document, Job

HUB = Path(__file__).resolve().parent.parent


class Hub:
    """A hub in its own folder, driven only through manage.py."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.database = folder / "hub.sqlite3"

    def run(self, *args, typed="", ok=True) -> str:
        done = subprocess.run([sys.executable, "manage.py", *map(str, args)], cwd=HUB, input=typed, text=True,
                              capture_output=True, timeout=60,
                              env={**os.environ, "DJANGO_SETTINGS_MODULE": "hubsite.settings",
                                   "HUB_DEV": "1", "HUB_DATA": str(self.folder)})
        assert (done.returncode == 0) is ok, done.stdout + done.stderr
        return done.stdout + done.stderr


ADD_PHOTOS = """
import hashlib, uuid
from field import sealing
from field.models import *
for page in range({count}):
    capture, document = uuid.uuid7(), uuid.uuid7()
    sealed = sealing.seal({{"capture_id": str(capture)}}, b"\\xff\\xd8\\xff" + b"x" * 5000)
    sealing.store(capture, sealed)
    Capture.objects.create(pk=capture, document=Document.objects.create(pk=document), page=1,
                           sha256=hashlib.sha256(sealed).hexdigest(), size=len(sealed))
    AuditEntry.record("capture.received")
"""


@pytest.fixture
def hub(tmp_path):
    """A hub with a key and three photos. `hub.secret` is what would be on paper."""
    hub = Hub(tmp_path / "live")
    hub.run("migrate", "-v0")
    hub.run("shell", "-v0", "-c", "from field import sealing; from field.models import *; s = sealing.create_key(); "
            "AuditEntry.record('hub.key_created', key_id=sealing.key_id())")
    hub.secret = (hub.folder / "hub-key").read_text()  # plain text everywhere but on Windows
    hub.run("shell", "-v0", "-c", ADD_PHOTOS.format(count=3))
    return hub


def restore(hub: Hub, folder: Path, new: Path) -> Hub:
    """What restore.ps1 does with the backup, without restic."""
    new.mkdir()
    (new / "hub.sqlite3").write_bytes((folder / "hub.sqlite3").read_bytes())
    (hub.folder / "captures").copy(new / "captures")
    return Hub(new)


def test_backup_is_consistent_while_another_connection_writes(hub, tmp_path):
    """Every transaction adds a pair of rows, so an odd count means a torn copy."""
    writer = sqlite3.connect(hub.database, timeout=20, check_same_thread=False)
    writer.execute("CREATE TABLE pairs (batch INTEGER, filler BLOB)")
    writer.commit()
    stop, batches = threading.Event(), [0]

    def write():
        while not stop.is_set():
            with writer:
                writer.execute("INSERT INTO pairs VALUES (?, randomblob(20000))", (batches[0],))
                writer.execute("INSERT INTO pairs VALUES (?, randomblob(20000))", (batches[0],))
            batches[0] += 1

    thread = threading.Thread(target=write)
    thread.start()
    try:
        hub.run("backup_db", tmp_path / "out")
    finally:
        before_stop = batches[0]
        stop.set()
        thread.join()
        writer.close()
    copy = sqlite3.connect(tmp_path / "out" / "hub.sqlite3")
    assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    counts = {n for (n,) in copy.execute("SELECT count(*) FROM pairs GROUP BY batch")}
    copied = copy.execute("SELECT count(DISTINCT batch) FROM pairs").fetchone()[0]
    copy.close()
    assert counts == {2}
    assert 0 < copied < before_stop, "the writer must have been active before and after the copy"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["hub.sqlite3", "restore-notes.json"]


def test_restore_into_a_fresh_folder_opens_photos(hub, tmp_path):
    hub.run("backup_db", tmp_path / "out")
    notes = json.loads((tmp_path / "out" / "restore-notes.json").read_text())
    assert notes["photos"] == 3 and re.fullmatch(r"[0-9a-f]{16}", notes["key_id"])
    assert hub.secret not in (tmp_path / "out" / "restore-notes.json").read_text()

    new = restore(hub, tmp_path / "out", tmp_path / "new")
    assert "The hub key is missing" in new.run("restore_check", ok=False)

    # Typed from paper: lower case, in groups.
    typed = " ".join(re.findall(".{1,8}", hub.secret.lower())) + "\n"
    said = new.run("restore_check", "--paper-key", typed=typed)
    assert f"Key {notes['key_id']} installed" in said and "Opened 3 photos" in said
    assert "on the paper is the right one" in new.run("restore_check", "--paper-key", typed=typed)
    # setup_hub afterwards (install.ps1 runs it) must keep this key.
    new.run("shell", "-v0", "-c", "from field.models import User; User.objects.create_user('a', role='admin')")
    assert notes["key_id"] in new.run("setup_hub")


def test_wrong_or_mistyped_paper_key_changes_nothing(hub, tmp_path):
    import pyrage
    hub.run("backup_db", tmp_path / "out")
    new = restore(hub, tmp_path / "out", tmp_path / "new")
    other = str(pyrage.x25519.Identity.generate())
    assert "Nothing was changed" in new.run("restore_check", "--paper-key", typed=other + "\n", ok=False)
    assert "not a complete hub key" in new.run("restore_check", "--paper-key", typed=hub.secret[:-1] + "\n", ok=False)
    assert not (new.folder / "hub-key").exists()
    assert "but this hub uses key" in hub.run("restore_check", "--paper-key", typed=other + "\n", ok=False)


def test_restore_check_notices_lost_and_altered_photos(hub):
    photo = next(hub.folder.glob("captures/*/*.age"))
    good = photo.read_bytes()
    photo.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
    assert "does not open" in hub.run("restore_check", ok=False)
    photo.unlink()
    assert "1 photos are missing" in hub.run("restore_check", ok=False)


def test_restore_check_says_when_it_proved_nothing(tmp_path):
    empty = Hub(tmp_path / "empty")
    empty.run("migrate", "-v0")
    empty.run("shell", "-v0", "-c", "from field import sealing; sealing.create_key()")
    assert "did NOT prove" in empty.run("restore_check")


def test_damaged_database_is_never_kept_as_a_backup(hub, tmp_path):
    hub.run("backup_db", tmp_path / "plain")  # also moves everything out of the -wal file
    db = sqlite3.connect(hub.database)
    page = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'field_capture'").fetchone()[0]
    size = db.execute("PRAGMA page_size").fetchone()[0]
    db.close()
    with open(hub.database, "r+b") as f:
        f.seek((page - 1) * size)
        f.write(b"\xff" * 500)
    hub.run("backup_db", tmp_path / "out", ok=False)
    assert not (tmp_path / "out" / "hub.sqlite3").exists()


def test_verify_audit(hub):
    said = hub.run("verify_audit")
    head = re.search(r"^[0-9a-f]{64}$", said, re.M)[0]
    hub.run("shell", "-v0", "-c", "from field.models import *; AuditEntry.record('login')")
    assert "is in the log" in hub.run("verify_audit", "--expect", head)
    assert "does not contain that hash" in hub.run("verify_audit", "--expect", "0" * 64, ok=False)

    # An administrator with a database tool can drop the triggers. The chain still shows it.
    db = sqlite3.connect(hub.database)
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        db.execute(f"DROP TRIGGER {name}")
    db.execute("UPDATE field_auditentry SET actor = 'someone else' WHERE id = 2")
    db.commit()
    db.close()
    assert "BROKEN at entry 2" in hub.run("verify_audit", ok=False)
    assert "possible break-in" in hub.run("check_hub", "--only", "audit", ok=False)


def test_removing_the_newest_entries_is_caught_only_by_the_written_hash(hub):
    head = re.search(r"^[0-9a-f]{64}$", hub.run("verify_audit"), re.M)[0]
    db = sqlite3.connect(hub.database)
    db.execute("DROP TRIGGER audit_no_delete")
    db.execute("DELETE FROM field_auditentry WHERE id = (SELECT max(id) FROM field_auditentry)")
    db.commit()
    db.close()
    hub.run("verify_audit")
    hub.run("verify_audit", "--expect", head, ok=False)


# --- check_hub, one problem at a time -----------------------------------------

def problems(name):
    return [text for problem, text in ops.run_checks([name]) if problem]


@contextmanager
def tls_listener(folder: Path, name: str, days: int):
    """A listener with a certificate for `name` that ends in `days`, and a context that trusts it."""
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = timezone.now()
    certificate = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key())
                   .serial_number(1).not_valid_before(now - timedelta(days=90))
                   .not_valid_after(now + timedelta(days=days, hours=1))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(key, hashes.SHA256()))
    pem = certificate.public_bytes(serialization.Encoding.PEM)
    file = folder / "both.pem"
    file.write_bytes(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(file)
    trusted = ssl.create_default_context(cadata=pem.decode())
    trusted.verify_flags &= ~ssl.VERIFY_X509_STRICT  # self-made certificates lack some fields

    def answer(listener):
        try:
            with listener.accept()[0] as raw, server.wrap_socket(raw, server_side=True) as tls:
                tls.recv(1)
        except OSError:  # the client refused the certificate, as some cases want
            pass

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=answer, args=(listener,), daemon=True)
        thread.start()
        yield listener.getsockname()[1], trusted
        thread.join(5)


@pytest.mark.django_db
class TestCheckHub:
    def test_healthy(self, capsys):
        AuditEntry.record("backup.finished", snapshot="abc")
        call_command("check_hub", "--only", "database", "key", "audit", "worker", "failed_jobs", "backup")
        assert "healthy" in capsys.readouterr().out

    def test_exit_code_and_saved_result(self, settings, capsys):
        with pytest.raises(SystemExit) as stopped:
            call_command("check_hub", "--save", "--only", "backup", "retention")
        assert stopped.value.code == 1
        saved = json.loads((settings.DATA_DIR / "last-check.json").read_text())
        assert "never been a backup" in saved["problems"][0] and "deletion is off" in saved["notes"][0]

    def test_old_backup(self, monkeypatch):
        now = timezone.now()
        monkeypatch.setattr("field.models.timezone.now", lambda: now - timedelta(days=5))
        AuditEntry.record("backup.finished", snapshot="abc")
        monkeypatch.undo()
        assert "5 days old" in problems("backup")[0]

    def test_key_missing_or_unreadable(self, monkeypatch):
        sealing._key_path().unlink()
        sealing._identity.cache_clear()
        assert "hub key is missing" in problems("key")[0]
        monkeypatch.setattr(sealing, "key_id", lambda: (_ for _ in ()).throw(OSError("Key not valid for use")))
        assert "this Windows account cannot open it" in problems("key")[0]

    def test_worker(self):
        long_ago = timezone.now() - timedelta(hours=1)
        assert not problems("worker")
        Job.objects.create(key="a", kind="open", run_after=long_ago)
        assert "1 photos or documents have waited" in problems("worker")[0]
        Job.objects.create(key="b", kind="read", state="running", lease_until=timezone.now() + timedelta(seconds=30))
        assert not problems("worker"), "a queue behind a slow document is normal"
        Job.objects.filter(key="b").update(lease_until=long_ago)
        assert "2 photos or documents have waited" in problems("worker")[0]

    def test_worker_service_stopped(self, monkeypatch):
        monkeypatch.setattr(ops, "_service_stopped", lambda name: True)
        assert "worker is stopped" in problems("worker")[0]

    def test_failed_jobs(self):
        Job.objects.create(key="old", kind="read", state="failed", finished_at=timezone.now() - timedelta(days=30))
        assert not problems("failed_jobs")
        Job.objects.create(key="new", kind="read", state="failed", finished_at=timezone.now())
        assert problems("failed_jobs")[0].startswith("1 photos")

    def test_disk(self, monkeypatch):
        usage = type("Usage", (), {"free": 2 * 1024 ** 3})
        monkeypatch.setattr(ops.shutil, "disk_usage", lambda path: usage)
        assert "2.0 GB left" in problems("disk")[0]

    def test_clock(self, monkeypatch):
        class Reply:
            headers = {"Date": "Tue, 01 Dec 2026 12:00:00 GMT"}
            __enter__ = lambda self: self
            __exit__ = lambda self, *a: None
        monkeypatch.setattr(ops, "urlopen", lambda *a, **k: Reply())
        real = timezone.datetime(2026, 12, 1, 12, 0, tzinfo=timezone.get_fixed_timezone(0))
        for minutes, words in ((9, "9 minutes fast"), (-9, "9 minutes slow"), (1, None)):
            monkeypatch.setattr(ops.timezone, "now", lambda: real + timedelta(minutes=minutes))
            assert (words in problems("clock")[0]) if words else not problems("clock")

    def test_clock_offline_is_a_note(self, monkeypatch):
        def offline(*args, **kwargs):
            raise OSError
        monkeypatch.setattr(ops, "urlopen", offline)
        assert ops.run_checks(["clock"]) == [(False, "The clock could not be compared with the internet. Look at it yourself.")]

    def test_clock_set_back(self, monkeypatch):
        AuditEntry.record("login")
        real = timezone.now()
        monkeypatch.setattr(ops.timezone, "now", lambda: real - timedelta(days=2))
        assert "was set back" in problems("clock")[0]

    def test_address(self, monkeypatch, settings):
        settings.DEV = False
        for address, bad in (("127.0.0.1", False), ("192.0.2.7", True)):
            monkeypatch.setattr(ops.socket, "getaddrinfo", lambda *a: [(None, None, None, None, (address, 443))])
            assert bool(problems("address")) is bad

    def test_web(self, monkeypatch):
        """Against a real listener that answers with an error, then against nothing."""
        class Broken(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_error(500)

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Broken) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            monkeypatch.setattr(ops, "HTTPConnection", lambda host, port, **k: HTTPConnection(host, server.server_port, **k))
            assert "answers with error 500" in problems("web")[0]
            server.shutdown()
        assert "does not answer" in problems("web")[0]

    def test_website_certificate(self, monkeypatch, settings, tmp_path):
        """Against a real TLS listener with certificates of different ages and names."""
        settings.DEV, settings.HOST = False, "hub.example.com"
        for name, days, words in (("hub.example.com", 60, None), ("hub.example.com", 5, "ends in"),
                                  ("hub.example.com", -1, "expired"), ("other.example.com", 60, "Hostname mismatch")):
            with tls_listener(tmp_path, name, days) as (port, trusted):
                connect = socket.create_connection
                with monkeypatch.context() as patch:
                    patch.setattr(ops.socket, "create_connection", lambda to, **k: connect(("127.0.0.1", port), **k))
                    patch.setattr(ops.ssl, "create_default_context", lambda: trusted)
                    found = problems("website")
            assert (words in found[0]) if words else not found, found

    def test_one_broken_check_does_not_hide_the_others(self, monkeypatch):
        monkeypatch.setitem(ops.CHECKS, "disk", lambda: 1 / 0)
        found = problems("disk") + problems("backup")
        assert "ZeroDivisionError" in found[0] and "never been a backup" in found[1]
