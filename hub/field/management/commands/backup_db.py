import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from field import ops
from field.models import AuditEntry


class Command(BaseCommand):
    help = ("Write a checked copy of the live database and restore notes into a folder. "
            "backup.ps1 calls this, then encrypts the folder and the sealed photos to the backup drive.")

    def add_arguments(self, parser):
        what = parser.add_mutually_exclusive_group(required=True)
        what.add_argument("folder", nargs="?", type=Path)
        what.add_argument("--finished", metavar="SNAPSHOT",
                          help="Record that a backup reached the drive and was verified")

    def handle(self, *args, folder, finished, **options):
        if finished:
            AuditEntry.record("backup.finished", snapshot=finished)
            self.stdout.write("Backup recorded.")
            return
        try:
            ops.copy_database(folder / "hub.sqlite3")
        except ops.OpsError as error:
            raise CommandError(str(error)) from error
        notes = ops.restore_notes()
        (folder / "restore-notes.json").write_text(json.dumps(notes, indent=2), encoding="utf-8")
        self.stdout.write(f"Database copied and checked. It lists {notes['photos']} photos.")
        self.stdout.write(f"Audit hash to write down: {notes['audit_hash'] or 'none yet'}")
