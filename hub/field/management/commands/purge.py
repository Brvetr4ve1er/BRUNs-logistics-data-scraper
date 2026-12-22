import time
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from field import records
from field.models import AuditEntry, Capture, Case

DAY = 24 * 60 * 60
MAX_STRAYS = 20


class Command(BaseCommand):
    help = "Delete closed families after HUB_RETENTION_DAYS, and files left behind by interrupted uploads."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Say what would be deleted, delete nothing")
        parser.add_argument("--all-strays", action="store_true", help=f"Delete stray photos even if over {MAX_STRAYS}")

    def handle(self, *args, dry_run, all_strays, **options):
        would = "Would delete" if dry_run else "Deleted"
        failed = 0
        for case in self._expired():
            if not dry_run:
                try:
                    records.delete_case(case)
                except OSError:  # a photo is in use; the family stays whole and is tried again next time
                    failed += 1
                    continue
            self.stdout.write(f"{would} family {case.pk}, closed {case.closed_at:%Y-%m-%d}.")
        if failed:
            self.stderr.write(f"{failed} families could not be deleted because a photo is in use.")

        temporary, strays = self._leftovers()
        if len(strays) > MAX_STRAYS and not all_strays:
            # A few come from uploads cut off by a crash. Many mean the database is older than the photos,
            # as after restoring a backup, and then these may be the only copies.
            self.stderr.write(f"Kept {len(strays)} photos that are not in the database. That many usually means an older "
                              "database was restored. Look into it first; --all-strays deletes them.")
            strays = []
        if not dry_run:
            for path in (*temporary, *strays):
                path.unlink(missing_ok=True)
            if temporary or strays:
                AuditEntry.record("purge.files", temporary=len(temporary), strays=len(strays))
        self.stdout.write(f"{would} {len(temporary)} temporary files and {len(strays)} stray photos.")

    def _expired(self):
        if settings.RETENTION_DAYS <= 0:
            return []
        limit = timezone.now() - timedelta(days=settings.RETENTION_DAYS)
        return list(Case.objects.filter(status=Case.Status.CLOSED, closed_at__lt=limit).order_by("closed_at"))

    def _leftovers(self):
        """Files older than a day: a younger one may belong to an upload happening right now."""
        old = [p for p in (*settings.DATA_DIR.glob(".tmp-*"), *(settings.DATA_DIR / "captures").glob("*/*"))
               if p.is_file() and time.time() - p.stat().st_mtime > DAY]
        known = set(Capture.objects.values_list("pk", flat=True))
        temporary = [p for p in old if p.name.startswith(".tmp-")]
        strays = [p for p in old if p.suffix == ".age" and not p.name.startswith(".tmp-") and _id(p.stem) not in known]
        return temporary, strays


def _id(name: str) -> UUID | None:
    try:
        return UUID(name)
    except ValueError:
        return None
