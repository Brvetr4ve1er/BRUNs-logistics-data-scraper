"""Runs the PowerShell scripts in hub/deploy on Linux.

Real: the scripts, restic, git, the database, the web program and the worker.
Replaced: what only Windows has (services, permissions, firewall, BitLocker, downloads).
So a pass does NOT mean the Windows-only calls work. Needs pwsh, restic, git and root on
Linux (for a private network, because serve.py always uses port 8000); skipped otherwise.
"""
import json
import os
import pty
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

from tests.test_ops import ADD_PHOTOS

HUB = Path(__file__).resolve().parent.parent
TOOLS = {name: shutil.which(name) for name in ("pwsh", "restic", "git", "unshare")}
pytestmark = pytest.mark.skipif(
    not all(TOOLS.values()) or sys.platform != "linux" or os.geteuid() != 0, reason="needs pwsh, restic, git and root")

TOKEN = "abcdefghijklmnopqrstuvwxyz0123456789ABCD"  # invented
PRIVATE_NETWORK = """
import fcntl, os, socket, struct, sys
with socket.socket() as s:
    fcntl.ioctl(s, 0x8914, struct.pack("16sh", b"lo", 1))  # switch the loopback on
os.execvp(sys.argv[1], sys.argv[1:])
"""

MOCKS = r"""
$global:Log = "$env:HUB_ROOT/calls.log"
function global:Note($text) { Add-Content $global:Log $text }
$global:Answers = [Collections.Queue]@($env:ANSWERS -split '\|' | Where-Object { $_ })
function global:Read-Host($Prompt, [switch]$AsSecureString) {
    if (-not $global:Answers.Count) { throw "asked without an answer: $Prompt" }
    $answer = $global:Answers.Dequeue()
    # The backup password is random: 'back' answers with what the screen just showed.
    if ($answer -eq 'back') { $answer = Get-Content "$env:HUB_ROOT/screen.txt" }
    if ($AsSecureString) { ConvertTo-SecureString $answer -AsPlainText -Force } else { $answer }
}
function global:Write-Host([Parameter(ValueFromPipeline)]$Object, $ForegroundColor) {
    if ("$Object" -match 'BACKUP PASSWORD:\s+(\S+)') { Set-Content "$env:HUB_ROOT/screen.txt" $Matches[1] }
    [Console]::WriteLine("$Object")
}
function global:Clear-Host { }

# Services: two real processes; Caddy is only noted.
$global:Running = @{}
function global:Start-Service($Name) {
    Note "start $Name"
    $python = "$HubFolder/.venv/bin/python"
    if ($Name -eq 'HubNightly') {
        Push-Location $HubFolder
        & $python manage.py purge | Out-Null; & $python manage.py check_hub --save | Out-Null
        Pop-Location
    }
    $arguments = @{ HubWeb = 'serve.py'; HubWorker = 'manage.py', 'worker' }[$Name]
    if ($arguments) {
        $global:Running[$Name] = Start-Process $python $arguments -WorkingDirectory $HubFolder -PassThru `
            -RedirectStandardOutput "$env:HUB_ROOT/$Name.out" -RedirectStandardError "$env:HUB_ROOT/$Name.err"
    }
}
function global:Stop-Service($Name, [switch]$Force) {
    Note "stop $Name"
    if ($global:Running[$Name]) { $global:Running[$Name].Kill(); $global:Running[$Name].WaitForExit(); $global:Running.Remove($Name) }
}
function global:Get-Service($Name, $ErrorAction) {
    if (-not (Test-Path "$env:HUB_ROOT/services/$Name.installed")) { return }
    [pscustomobject]@{ Name = $Name } | Add-Member -PassThru ScriptMethod WaitForStatus { param($status, $time) }
}

# Permissions and downloads. Aliases win over the functions that common.ps1 defines later.
function global:Mock-Folders {
    Note 'folders'
    foreach ($f in 'data/captures', 'tools', 'services', 'caddy', 'secrets', 'logs') { New-Item -ItemType Directory -Force "$env:HUB_ROOT/$f" | Out-Null }
}
function global:Mock-Environment { Note 'python'; if (-not (Test-Path "$HubFolder/.venv")) { New-Item -ItemType SymbolicLink "$HubFolder/.venv" -Target $env:REAL_VENV | Out-Null } }
function global:Mock-Nothing { }
function global:Mock-FolderAccess($Path) { New-Item -ItemType Directory -Force $Path | Out-Null }
Set-Alias -Scope Global Initialize-Folders Mock-Folders
Set-Alias -Scope Global Set-FolderAccess Mock-FolderAccess
Set-Alias -Scope Global Install-PythonEnvironment Mock-Environment
function global:Mock-Drives { $env:DRIVE }
Set-Alias -Scope Global Get-OtherDrives Mock-Drives
foreach ($name in 'Assert-Admin', 'Install-Restic', 'Install-Winsw', 'Install-Caddy') { Set-Alias -Scope Global $name Mock-Nothing }

# What install.ps1 asks Windows.
function global:Get-ItemProperty { [pscustomobject]@{ EditionID = 'Core' } }
function global:Get-CimInstance($Class, $Filter) {
    if ($Class -eq 'Win32_Service') { return [pscustomobject]@{ StartName = "NT SERVICE\$($Filter -replace ""Name='|'"")" } }
    [pscustomobject]@{ Caption = 'Microsoft Windows 11 Home'; BuildNumber = '26200' }
}
function global:Get-PSDrive { [pscustomobject]@{ Free = 100GB } }
function global:Get-Tpm { [pscustomobject]@{ TpmPresent = $true; TpmReady = $true } }
function global:Get-BitLockerVolume { [pscustomobject]@{ ProtectionStatus = 'On'; KeyProtector = @([pscustomobject]@{ KeyProtectorType = 'Tpm' }) } }
function global:Get-NetTCPConnection { }
function global:Get-NetFirewallRule { }
function global:Remove-NetFirewallRule { }
function global:Get-NetFirewallProfile { [pscustomobject]@{ Enabled = 'True'; DefaultInboundAction = 'NotConfigured' } }
function global:Get-NetConnectionProfile { [pscustomobject]@{ Name = 'Office'; NetworkCategory = 'Public' } }
function global:New-NetFirewallRule { Note "firewall $args" }
function global:New-ScheduledTaskAction { Note "task $args" }
function global:New-ScheduledTaskTrigger { }
function global:New-ScheduledTaskSettingsSet { }
function global:New-ScheduledTaskPrincipal { }
function global:Register-ScheduledTask { }
# No certificate can arrive in a test, so do not wait minutes for it.
function global:Start-Sleep { [Threading.Thread]::Sleep(700); if ($env:HURRY) { $global:Clock += 20 } }
$global:Clock = 0
function global:Get-Date { (Microsoft.PowerShell.Utility\Get-Date).AddSeconds($global:Clock) }

$PSNativeCommandUseErrorActionPreference = $false
$env:PUBLIC = $env:HUB_ROOT; New-Item -ItemType Directory -Force "$env:PUBLIC/Desktop" | Out-Null
$env:SystemDrive = '/nowhere'; $env:SystemRoot = '/nowhere'; $env:PROCESSOR_ARCHITECTURE = 'AMD64'
$HubFolder = "$env:HUB_ROOT/app/hub"
$script, $rest = $args
$named = @{}; for ($i = 0; $i -lt $rest.Count; $i += 2) { $named[$rest[$i]] = if ($rest[$i + 1] -eq 'on') { $true } else { $rest[$i + 1] } }
try { & "$HubFolder/deploy/$script" @named; $code = 0 }
catch { [Console]::WriteLine("STOPPED: $_"); [Console]::WriteLine($_.ScriptStackTrace); $code = 1 }
foreach ($process in $global:Running.Values) { $process.Kill() }
exit $code
"""


class Pc:
    """One office PC: a folder that stands for C:\\FieldHub."""

    def __init__(self, root: Path, source: Path):
        self.root, self.hub, self.data = root, root / "app" / "hub", root / "data"
        root.mkdir()
        git("clone", "-q", source, root / "app")
        (self.hub / ".venv").symlink_to(HUB / ".venv")
        for folder in ("tools", "services", "secrets", "caddy", "data", "logs"):
            (root / folder).mkdir()
        (root / "tools" / "restic.exe").symlink_to(TOOLS["restic"])
        # Stand-ins that only say how they were called.
        for name, more in (("caddy.exe", ""), ("winsw.exe", """
case $1 in install) touch "${0%.exe}.installed";; uninstall) rm "${0%.exe}.installed";; esac""")):
            tool = root / "tools" / name
            tool.write_text(f'#!/bin/sh\necho "$(basename "$0") $*" >> {root}/calls.log{more}\n')
            tool.chmod(0o755)
        self.mocks = root / "mocks.ps1"
        self.mocks.write_text(MOCKS)

    def command(self, script, *named) -> list[str]:
        return [TOOLS["unshare"], "-n", sys.executable, "-c", PRIVATE_NETWORK,
                TOOLS["pwsh"], "-NoProfile", "-File", str(self.mocks), script, *map(str, named)]

    def run(self, script, *named, answers=(), ok=True, **env) -> str:
        done = subprocess.run(
            self.command(script, *named),
            env={**os.environ, "HUB_ROOT": str(self.root), "REAL_VENV": str(HUB / ".venv"), "ANSWERS": "|".join(answers),
                 "DJANGO_SETTINGS_MODULE": "hubsite.settings", "HOME": str(self.root), **env},
            input=env.pop("typed", ""), capture_output=True, text=True, timeout=300)
        said = done.stdout + done.stderr
        assert (done.returncode == 0) is ok, said
        return said

    def manage(self, *args, typed="") -> str:
        done = subprocess.run([sys.executable, "manage.py", *args], cwd=self.hub, input=typed, text=True, capture_output=True,
                              env={**os.environ, "DJANGO_SETTINGS_MODULE": "hubsite.settings", "HUB_DEV": "",
                                   "HUB_HOST": "hub.example.com", "HUB_DATA": str(self.data)})
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    def calls(self) -> list[str]:
        log = self.root / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def commit(self) -> str:
        return git("-C", self.root / "app", "rev-parse", "HEAD")

    def rows(self, sql: str) -> list:
        db = sqlite3.connect(self.data / "hub.sqlite3")
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()


def git(*args) -> str:
    done = subprocess.run([TOOLS["git"], *map(str, args)], capture_output=True, text=True, env={
        **os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    """A repository with this program as v1, a good v2, and three broken ones."""
    repo = tmp_path_factory.mktemp("source") / "repo"
    skip = shutil.ignore_patterns(".venv", "data", "staticfiles", "__pycache__", "node_modules", ".pytest_cache", "phone-src")
    shutil.copytree(HUB, repo / "hub", ignore=skip)
    shutil.copytree(HUB.parent / "core", repo / "core", ignore=skip)
    (repo / ".gitignore").write_text(".venv\n.venv-before-update\nstaticfiles/\n__pycache__/\n")
    git("init", "-q", "-b", "main", repo)

    def version(tag, *changes):
        for path, text in changes:
            (repo / path).write_text(text)
        git("-C", repo, "add", "-A")
        git("-C", repo, "commit", "-q", "--allow-empty", "-m", tag)
        git("-C", repo, "tag", tag)

    leaf = sorted(p.stem for p in (repo / "hub/field/migrations").glob("0*.py"))[-1]
    migration = ("from django.db import migrations\n\nclass Migration(migrations.Migration):\n"
                 f"    dependencies = [('field', '{leaf}')]\n    operations = [migrations.RunSQL('CREATE TABLE added (x)')")
    new = "hub/field/migrations/9001_added.py"
    version("v1")
    version("v2", (new, migration + "]\n"))
    version("v3-crash", (new, migration + ", migrations.RunSQL('NOT SQL')]\n"))
    version("v4-web", (new, migration + "]\n"), ("hub/serve.py", "raise SystemExit('broken')\n"))
    git("-C", repo, "checkout", "-q", "v1")
    return repo


@pytest.fixture
def pc(tmp_path, source):
    """A PC with an installed hub, three photos and an empty drive."""
    pc = Pc(tmp_path / "FieldHub", source)
    pc.manage("migrate", "-v0")
    pc.manage("shell", "-v0", "-c", "from field import sealing; from field.models import *; sealing.create_key(); "
              "AuditEntry.record('hub.key_created', key_id=sealing.key_id())")
    pc.manage("shell", "-v0", "-c", ADD_PHOTOS.format(count=3))
    (pc.root / "hub.json").write_text(json.dumps({"Host": "hub.example.com", "RetentionDays": "0"}))
    for service in ("HubWeb", "HubWorker", "HubCaddy", "HubNightly"):
        (pc.root / "services" / f"{service}.installed").touch()
    pc.paper = (pc.data / "hub-key").read_text()
    pc.drive = tmp_path / "drive"
    pc.drive.mkdir()
    return pc


def backed_up(pc) -> str:
    pc.run("backup.ps1", "Drive", pc.drive, answers=["yes", "back"])
    return (pc.root / "secrets" / "backup-password.txt").read_text()


def test_backup_then_restore_on_another_pc(pc, tmp_path, source):
    said = pc.run("backup.ps1", "Drive", pc.drive, answers=["yes", "back"])
    assert "Backup finished and checked" in said and "UNPLUG" in said
    assert not (pc.data / "backup").exists() and not (pc.data / "backup-proof").exists(), "no copies left behind"
    assert pc.rows("SELECT count(*) FROM field_auditentry WHERE action = 'backup.finished'") == [(1,)]
    password = (pc.root / "secrets" / "backup-password.txt").read_text()
    assert re.fullmatch(r"([A-Z2-9]{5}-){4}[A-Z2-9]{5}", password)
    raw = b"".join(p.read_bytes() for p in pc.drive.rglob("*") if p.is_file())
    assert b"SQLite format" not in raw and pc.paper.encode() not in raw

    # A second backup asks nothing and takes new photos along.
    pc.manage("shell", "-v0", "-c", ADD_PHOTOS.format(count=2))
    pc.run("backup.ps1", "Drive", pc.drive)

    # The PC is gone. On the new one there is only the drive and the paper.
    new = Pc(tmp_path / "NewPc", source)
    stopped = new.run("restore.ps1", "Drive", pc.drive, answers=["AAAAA-BBBBB"], ok=False)
    assert "wrong password" in stopped and not (new.root / "secrets" / "backup-password.txt").exists()

    # Right password, wrong paper: the data stays, and the second try only needs the key.
    stopped = new.run("restore.ps1", "Drive", pc.drive, answers=[password.lower()], typed="AGE-SECRET-KEY-1WRONG\n", ok=False)
    assert "not a complete hub key" in stopped
    said = new.run("restore.ps1", "Drive", pc.drive, typed=pc.paper + "\n")
    assert "Opened 5 photos" in said and "Now run install.ps1" in said
    assert "already holds a hub" in new.run("restore.ps1", "Drive", pc.drive, ok=False)
    assert "5 photo files are present" in new.manage("restore_check", "--all")

    # What emergencies.md says to do next: the installer accepts the restored hub and keeps its key.
    # The old PC had no administrator in this test, so one is made first.
    new.manage("shell", "-v0", "-c", "from field.models import User; User.objects.create_user('owner', role='admin')")
    new.run("install.ps1", answers=["hub.example.com", "0", TOKEN], HURRY="1")
    assert "5 photo files are present" in new.manage("restore_check", "--all")


def test_restore_over_a_damaged_database(pc):
    backed_up(pc)
    pc.data.rename(pc.root / "data-damaged")
    pc.data.mkdir()
    said = pc.run("restore.ps1", "Drive", pc.drive, typed=pc.paper + "\n")
    assert "Opened 3 photos" in said and "Now run install.ps1" in said


def test_the_drive_does_not_hold_the_hub_key(pc):
    password = backed_up(pc)
    listed = subprocess.run([TOOLS["restic"], "-r", pc.drive / "field-hub-backup", "--no-cache", "ls", "latest"],
                            env={**os.environ, "RESTIC_PASSWORD": password}, capture_output=True, text=True).stdout
    assert "/backup/hub.sqlite3" in listed and listed.count(".age") == 3
    assert "hub-key" not in listed and "django-secret" not in listed


def test_drill_leaves_the_real_hub_alone(pc, tmp_path):
    backed_up(pc)
    before = sorted(p.name for p in pc.data.iterdir())
    said = pc.run("restore.ps1", "Drive", pc.drive, "Target", tmp_path / "drill", typed=pc.paper + "\n")
    assert "The drill worked" in said and "Opened 3 photos" in said
    assert sorted(p.name for p in pc.data.iterdir()) == before


def test_the_drive_catches_a_rewritten_audit_log(pc):
    backed_up(pc)
    noted = (pc.drive / "field-hub-audit.txt").read_text().split()[-1]
    assert noted in {h for (h,) in pc.rows("SELECT hash FROM field_auditentry")}
    pc.manage("shell", "-v0", "-c",  # every hash fits again, as after a careful forgery
              "from field.models import AuditEntry; from django.db import connection\n"
              "with connection.cursor() as c: c.execute('DROP TRIGGER audit_no_delete'); c.execute('DELETE FROM field_auditentry')\n"
              "AuditEntry.record('hub.key_created', key_id='x')")
    assert "unbroken" in pc.manage("verify_audit")
    said = pc.run("backup.ps1", "Drive", pc.drive, answers=["no"], ok=False)
    assert "someone changed it" in said and "Nothing was written to the drive" in said


def test_damaged_drive_is_not_recorded_as_a_backup(pc):
    backed_up(pc)
    for pack in (pc.drive / "field-hub-backup" / "data").rglob("*"):
        if pack.is_file():
            pack.chmod(0o600)
            pack.write_bytes(pack.read_bytes()[:-50])
    pc.run("backup.ps1", "Drive", pc.drive, ok=False)
    assert pc.rows("SELECT count(*) FROM field_auditentry WHERE action = 'backup.finished'") == [(1,)]


def test_update_to_a_good_version(pc, source):
    backed_up(pc)
    said = pc.run("update.ps1", "Tag", "v2", answers=["yes"], HURRY="1", DRIVE=str(pc.drive))
    assert "Backup finished and checked" in said and "The hub now runs v2" in said
    assert pc.commit() == git("-C", source, "rev-parse", "v2")
    assert pc.rows("SELECT name FROM sqlite_master WHERE name = 'added'")
    calls = pc.calls()
    assert calls.index("start HubWeb") < calls.index("start HubCaddy")
    assert not (pc.hub / ".venv-before-update").exists() and not (pc.data / "before-update").exists()


@pytest.mark.parametrize("tag", ["v3-crash", "v4-web"])
def test_a_bad_version_is_rolled_back_with_its_database(pc, source, tag):
    entries = pc.rows("SELECT id, hash FROM field_auditentry")
    said = pc.run("update.ps1", "Tag", tag, "SkipDriveBackup", "on", answers=["yes"], ok=False, HURRY="1")
    assert "The old version and its data are back and running" in said
    assert pc.commit() == git("-C", source, "rev-parse", "v1")
    assert not pc.rows("SELECT name FROM sqlite_master WHERE name = 'added'")
    assert pc.rows("SELECT id, hash FROM field_auditentry") == entries
    assert "3 photo files are present" in pc.manage("restore_check")
    # The network was only let back in after the old version was running again.
    calls = pc.calls()
    assert calls.count("start HubCaddy") == 1 and calls[-1] == "start HubCaddy"
    # The broken version was stopped before its database was replaced.
    assert calls.count("stop HubWorker") == 2 and calls.count("stop HubCaddy") == 2


def test_update_refuses_local_changes_and_unknown_versions(pc):
    assert "git rev-parse failed" in pc.run("update.ps1", "Tag", "v99", "SkipDriveBackup", "on", ok=False)
    (pc.hub / "serve.py").write_text("changed")
    assert "changed on this PC" in pc.run("update.ps1", "Tag", "v2", "SkipDriveBackup", "on", ok=False)
    assert pc.calls() == [], "nothing was stopped"


def talk(command, env, replies) -> tuple[int, str]:
    """Hold the conversation of a person at a real terminal."""
    pid, screen = pty.fork()
    if pid == 0:
        os.execvpe(command[0], command, env)
    said, seen = "", 0
    try:
        while True:
            if replies and (found := re.search(replies[0][0], said[seen:])):
                reply = replies.pop(0)[1]
                seen += found.end()
                os.write(screen, ((reply(said) if callable(reply) else reply) + "\n").encode())
            said += os.read(screen, 65536).decode(errors="replace")
    except OSError:  # Linux says this when the other side has finished
        pass
    os.close(screen)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), said


def test_install_from_nothing_then_again(tmp_path, source):
    pc = Pc(tmp_path / "FieldHub", source)
    token = TOKEN
    env = {**os.environ, "HUB_ROOT": str(pc.root), "REAL_VENV": str(HUB / ".venv"), "HURRY": "1", "HOME": str(pc.root),
           "DJANGO_SETTINGS_MODULE": "hubsite.settings", "ANSWERS": f"Hub.Example.com|365|{token}|Enter", "TERM": "dumb"}
    paper = {}

    def read_key(said):
        paper["key"] = re.search(r"AGE-SECRET-KEY-1[A-Z0-9]{58}", said)[0]
        return paper["key"]

    code, said = talk(pc.command("install.ps1"), env, [
        ("Username", "owner"), ("Email", ""), ("Password: ", "correct horse battery staple"),
        (r"\(again\)", "correct horse battery staple"),
        ("from the paper, then", lambda said: "AGE-SECRET-KEY-1" + "Q" * 58),  # copied wrongly the first time
        ("from the paper, then", read_key)])
    assert code == 0, said
    assert "The paper and the key are not the same" in said and "on the paper is the right one" in said
    for expected in ("Windows Home cannot ask for a PIN", "WITHOUT a PIN", "treats 'Office' as public",
                     "The services can open the database and the key", "Installed. Next: make the first backup"):
        assert expected in said
    assert pc.rows("SELECT username, role FROM field_user") == [("owner", "admin")]
    assert json.loads((pc.root / "hub.json").read_text()) == {"Host": "hub.example.com", "RetentionDays": "365"}
    assert (pc.root / "caddy" / "dns-token.env").read_text() == f"DNS_TOKEN={token}\n"
    button = (pc.root / "Desktop" / "Back up the field hub.cmd").read_text()
    assert f"-File {pc.hub}/deploy/backup.ps1'" in button and "-Verb RunAs" in button
    calls = "\n".join(pc.calls())
    assert "HubWeb.exe install" in calls and "uninstall" not in calls
    assert "-LocalPort 443" in calls and "-Profile Private" in calls and " 80 " not in calls
    # Neither secret is anywhere it could be read by others.
    for file in (*pc.root.glob("services/*"), *pc.root.glob("*.json"), pc.root / "calls.log"):
        assert token not in file.read_text(errors="replace") and paper["key"] not in file.read_text(errors="replace")

    said = pc.run("install.ps1", HURRY="1")  # asks nothing
    assert "already exists" in said and "DNS token kept" in said
    assert "HubWeb.exe uninstall" in "\n".join(pc.calls())

    # A shorter period deletes families for good, so it shows them first.
    pc.manage("shell", "-v0", "-c", "from field.models import *; from django.utils import timezone; from datetime import timedelta; "
              "Case.objects.create(name='x', status='closed', closed_at=timezone.now() - timedelta(days=100))")
    said = pc.run("install.ps1", "RetentionDays", "90", answers=["no"], ok=False, HURRY="1")
    assert "Would delete family 1" in said and pc.rows("SELECT count(*) FROM field_case") == [(1,)]


def test_install_never_makes_a_new_key_for_old_photos(pc):
    (pc.data / "hub-key").unlink()
    said = pc.run("install.ps1", answers=[TOKEN], ok=False, HURRY="1")
    assert "database but no hub key" in said and not (pc.data / "hub-key").exists()


def test_service_files(pc):
    pc.run("install.ps1", answers=[TOKEN], HURRY="1")
    services = {p.stem: ElementTree.parse(p).getroot() for p in pc.root.glob("services/*.xml")}
    assert sorted(services) == ["HubCaddy", "HubNightly", "HubWeb", "HubWorker"]
    for name, service in services.items():
        assert service.findtext("id") == service.findtext("serviceaccount/user") == name
        assert service.findtext("serviceaccount/domain") == "NT SERVICE"
        assert service.findtext("startmode") == ("Manual" if name == "HubNightly" else "Automatic")
        assert bool(service.findall("onfailure")) is (name != "HubNightly")
        assert {e.get("name") for e in service.findall("env")} >= {"HUB_HOST"}
    assert services["HubWorker"].findtext("arguments") == "manage.py worker"
    assert "HUB_DATA" not in {e.get("name") for e in services["HubCaddy"].findall("env")}
