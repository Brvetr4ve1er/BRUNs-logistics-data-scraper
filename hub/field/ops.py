"""Backup, restore and health checks, shared by the commands backup_db,
restore_check, verify_audit and check_hub."""
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
from collections.abc import Iterator
from datetime import timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

import pyrage
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from . import sealing
from .models import AuditEntry, Capture, Job

BACKUP_MAX_AGE = timedelta(days=3)
MIN_FREE_BYTES = 10 * 1024 ** 3
CERTIFICATE_MIN_DAYS = 14
CLOCK_TOLERANCE_SECONDS = 120  # phones are refused at 300
JOB_PATIENCE = timedelta(minutes=10)
FAILED_JOB_WINDOW = timedelta(days=7)
# Caddy already talks to this server for certificates, so asking it the time tells no one new.
TIME_SOURCE = "https://acme-v02.api.letsencrypt.org/directory"


class OpsError(Exception):
    """Something the administrator must act on, in words they can use."""


# --- Database copies ---------------------------------------------------------

def database_path() -> Path:
    return Path(connection.settings_dict["NAME"])


def database_problem(db: sqlite3.Connection) -> str:
    """Empty when the file is sound."""
    found = [row[0] for row in db.execute("PRAGMA integrity_check(5)")]
    if found != ["ok"]:
        return "; ".join(found)
    if broken := db.execute("PRAGMA foreign_key_check").fetchall():
        return f"{len(broken)} rows point to records that do not exist"
    return ""


def copy_database(target: Path) -> None:
    """A consistent, checked copy, made while the hub keeps working."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    source, copy = sqlite3.connect(database_path(), timeout=20), sqlite3.connect(partial)
    try:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")  # one plain file, no -wal beside it
        problem = database_problem(copy)
    finally:
        copy.close()
        source.close()
    if problem:
        partial.unlink()
        raise OpsError(f"The database copy failed its check: {problem}")
    os.replace(partial, target)


def restore_notes() -> dict:
    """What someone needs to know to rebuild the hub. No secrets and no names."""
    try:
        key_id = sealing.key_id()
    except (sealing.SealError, OSError):
        key_id = ""
    return {"host": settings.HOST, "key_id": key_id, "code_version": _code_version(),
            "made_at": timezone.now().isoformat(timespec="seconds"),
            "photos": Capture.objects.count(), "audit_hash": audit_head()}


def _code_version() -> str:
    if not (git := shutil.which("git")):
        return "unknown"
    done = subprocess.run([git, "-C", str(settings.BASE_DIR), "describe", "--tags", "--always"],
                          capture_output=True, text=True)
    return done.stdout.strip() or "unknown"


# --- Hub key on paper --------------------------------------------------------

def use_paper_key(text: str) -> tuple[str, bool]:
    """Install the key from the paper, or compare it with the key already here.

    Returns (key id, whether it was installed)."""
    try:
        identity = pyrage.x25519.Identity.from_str("".join(text.split()).upper())
    except pyrage.IdentityError:
        raise OpsError("That is not a complete hub key. It has 74 characters and starts with "
                       "AGE-SECRET-KEY-1. Compare it with the paper, character by character.") from None
    typed = hashlib.sha256(str(identity.to_public()).encode()).hexdigest()[:16]
    if sealing.has_key():
        if typed != sealing.key_id():
            raise OpsError(f"This paper holds key {typed}, but this hub uses key {sealing.key_id()}.")
        return typed, False
    created = AuditEntry.objects.filter(action="hub.key_created").order_by("-id").first()
    if created and created.detail.get("key_id") != typed:
        raise OpsError(f"This paper holds key {typed}, but the photos in this hub "
                       f"need key {created.detail.get('key_id')}. Nothing was changed.")
    sealing.import_key(str(identity))
    AuditEntry.record("hub.key_imported", key_id=typed)
    return typed, True


# --- Photos ------------------------------------------------------------------

def missing_photos() -> list[str]:
    return [str(pk) for pk, size in Capture.objects.values_list("pk", "size")
            if not (path := sealing.capture_path(pk)).exists() or path.stat().st_size != size]


def open_sample(count: int | None) -> int:
    """Open that many random photos (None: all). Returns how many; raises at the first failure."""
    # Without a document the photo never opened here in the first place.
    photos = Capture.objects.filter(document__isnull=False).order_by("?")
    opened = 0
    for photo in photos if count is None else photos[:count]:
        try:
            sealed = sealing.capture_path(photo.pk).read_bytes()
            if hashlib.sha256(sealed).hexdigest() != photo.sha256:
                raise sealing.SealError("The file does not match its recorded hash.")
            sealing.open_sealed(sealed)
        except (OSError, sealing.SealError) as error:
            raise OpsError(f"Photo {photo.pk} does not open: {error}") from error
        opened += 1
    return opened


# --- Audit log ---------------------------------------------------------------

def audit_head() -> str:
    return AuditEntry.objects.order_by("-id").values_list("hash", flat=True).first() or ""


# --- Health checks -----------------------------------------------------------
# Each check yields (is_problem, sentence).

Finding = tuple[bool, str]


def check_database() -> Iterator[Finding]:
    connection.ensure_connection()
    if problem := database_problem(connection.connection):
        yield True, f"The database is damaged: {problem}. Stop using the hub and restore the last backup."
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        yield True, "The database is older than the program. Run: hub.ps1 migrate"


def check_key() -> Iterator[Finding]:
    try:
        sealing.key_id()
    except sealing.SealError:
        yield True, ("The hub key is missing, so no photo can be opened. "
                     "Take the paper key and run: hub.ps1 restore_check --paper-key")
    except OSError as error:
        yield True, f"The hub key is there, but this Windows account cannot open it ({error})."


def check_disk() -> Iterator[Finding]:
    free = shutil.disk_usage(settings.DATA_DIR).free
    if free < MIN_FREE_BYTES:
        yield True, f"The disk is almost full: {free / 1024 ** 3:.1f} GB left. Photos stop arriving when it is full."


def check_audit() -> Iterator[Finding]:
    if (broken := AuditEntry.first_broken()) is not None:
        yield True, (f"The audit log was changed or damaged at entry {broken}. "
                     "Treat this as a possible break-in: see emergencies.md.")


def _service_stopped(name: str) -> bool:
    if sys.platform != "win32":
        return False
    done = subprocess.run(["sc.exe", "query", name], capture_output=True, text=True, errors="replace")
    return "RUNNING" not in done.stdout  # sc.exe prints this word in every Windows language


def check_worker() -> Iterator[Finding]:
    now = timezone.now()
    if _service_stopped("HubWorker"):
        yield True, "The worker is stopped, so photos arrive but are not read. Run: Start-Service HubWorker"
        return
    waiting = Job.objects.filter(state=Job.State.QUEUED, run_after__lt=now - JOB_PATIENCE)
    stuck = Job.objects.filter(state=Job.State.RUNNING, lease_until__lt=now - JOB_PATIENCE)
    busy = Job.objects.filter(state=Job.State.RUNNING, lease_until__gte=now)
    if (count := waiting.count() + stuck.count()) and not busy.exists():
        yield True, (f"The worker is not working: {count} photos or documents have waited over "
                     f"{JOB_PATIENCE.seconds // 60} minutes. Run: Restart-Service HubWorker")


def check_failed_jobs() -> Iterator[Finding]:
    failed = Job.objects.filter(state=Job.State.FAILED, finished_at__gt=timezone.now() - FAILED_JOB_WINDOW)
    if count := failed.count():
        yield True, (f"{count} photos or documents could not be read in the last {FAILED_JOB_WINDOW.days} days. "
                     "Open the inbox: they need a person.")


def check_backup() -> Iterator[Finding]:
    last = AuditEntry.objects.filter(action="backup.finished").order_by("-id").first()
    how = "Plug in the backup drive and run backup.ps1."
    if last is None:
        yield True, f"There has never been a backup. {how}"
    elif (age := timezone.now() - last.at) > BACKUP_MAX_AGE:
        yield True, f"The last backup is {age.days} days old ({timezone.localtime(last.at):%d %B %Y}). {how}"


def check_clock() -> Iterator[Finding]:
    newest = AuditEntry.objects.order_by("-id").first()
    if newest and newest.at > timezone.now() + timedelta(seconds=CLOCK_TOLERANCE_SECONDS):
        yield True, (f"The PC clock was set back: the audit log already has an entry from "
                     f"{timezone.localtime(newest.at):%d %B %Y %H:%M}. Correct the clock.")
        return
    try:
        with urlopen(Request(TIME_SOURCE, method="HEAD"), timeout=10) as reply:
            off = (timezone.now() - parsedate_to_datetime(reply.headers["Date"])).total_seconds()
    except (OSError, TypeError, ValueError):
        yield False, "The clock could not be compared with the internet. Look at it yourself."
        return
    if abs(off) > CLOCK_TOLERANCE_SECONDS:
        yield True, (f"The PC clock is {abs(off) / 60:.0f} minutes {'fast' if off > 0 else 'slow'}. "
                     "Phones are refused when it is wrong. Turn on 'Set time automatically' in Windows.")


def check_address() -> Iterator[Finding]:
    if settings.DEV:
        return
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(settings.HOST, 443, socket.AF_INET)}
    except OSError:
        yield False, f"This PC cannot look up {settings.HOST}. See 'Phones cannot find the hub' in install.md."
        return
    for address in addresses:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.bind((address, 0))  # only works for an address of this PC
            except OSError:
                yield True, (f"{settings.HOST} points to {address}, which is not this PC. "
                             "Phones cannot find the hub. Give the PC its fixed address again, or correct the DNS record.")


def check_web() -> Iterator[Finding]:
    """Ask the web program itself, without Caddy."""
    try:
        visit = HTTPConnection("127.0.0.1", 8000, timeout=20)
        visit.request("GET", "/login/", headers={"Host": settings.HOST, "X-Forwarded-Proto": "https"})
        status = visit.getresponse().status
        visit.close()
    except (OSError, HTTPException):
        status = None
    if status != 200:
        yield True, (f"The web program {f'answers with error {status}' if status else 'does not answer'}. "
                     "Run: Restart-Service HubWeb")


def check_website() -> Iterator[Finding]:
    """Connect the way a phone does: through Caddy, checking the certificate."""
    if settings.DEV:
        return
    try:
        with (socket.create_connection(("127.0.0.1", 443), timeout=10) as raw,
              ssl.create_default_context().wrap_socket(raw, server_hostname=settings.HOST) as tls):
            expires = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
    except ssl.SSLCertVerificationError as error:
        yield True, f"Phones refuse the hub's certificate: {error.verify_message}. Look at the HubCaddy log."
        return
    except ssl.SSLError:
        yield True, "The hub has no certificate yet. Check the internet connection, then the HubCaddy log."
        return
    except OSError:
        yield True, "Caddy does not answer, so nobody can reach the hub. Run: Restart-Service HubCaddy"
        return
    days = int((expires - timezone.now().timestamp()) // 86400)
    if days < CERTIFICATE_MIN_DAYS:
        yield True, (f"The certificate ends in {days} days and was not renewed. Then no phone can connect. "
                     "Check the internet connection and the DNS token, then: Restart-Service HubCaddy")


def check_retention() -> Iterator[Finding]:
    if not settings.RETENTION_DAYS:
        yield False, "Automatic deletion is off: HUB_RETENTION_DAYS is not set."


CHECKS = {
    "database": check_database, "key": check_key, "disk": check_disk, "audit": check_audit,
    "worker": check_worker, "failed_jobs": check_failed_jobs, "backup": check_backup, "clock": check_clock,
    "web": check_web, "address": check_address, "website": check_website, "retention": check_retention,
}


def run_checks(only: list[str] | None = None) -> list[Finding]:
    findings = []
    for name in only or CHECKS:
        try:
            findings += CHECKS[name]()
        except Exception as error:  # one broken check must not hide the others
            findings.append((True, f"The check '{name}' itself failed: {type(error).__name__}: {error}"))
    return findings


def save_findings(findings: list[Finding]) -> None:
    path = settings.DATA_DIR / "last-check.json"
    path.write_text(json.dumps({
        "at": timezone.now().isoformat(timespec="seconds"),
        "problems": [text for problem, text in findings if problem],
        "notes": [text for problem, text in findings if not problem]}, indent=2), encoding="utf-8")
