from django.core.management.base import BaseCommand, CommandError

from field.models import AuditEntry


class Command(BaseCommand):
    help = "Check that no audit entry was changed or removed, and print the latest hash to keep off this PC."

    def add_arguments(self, parser):
        parser.add_argument("--expect", metavar="HASH",
                            help="A hash you wrote down earlier. Fails if the log no longer contains it, "
                                 "which is how a rewritten log is caught.")

    def handle(self, *args, expect, **options):
        if (broken := AuditEntry.first_broken()) is not None:
            raise CommandError(f"BROKEN at entry {broken}. Entries before it are intact. See emergencies.md.")
        if expect and not AuditEntry.objects.filter(hash=expect.strip().lower()).exists():
            raise CommandError("The log is unbroken but does not contain that hash: it was rewritten or shortened, "
                               "or the hash was copied wrongly. See emergencies.md.")
        last = AuditEntry.objects.order_by("-id").first()
        if last is None:
            self.stdout.write("The audit log is empty.")
            return
        self.stdout.write(f"{AuditEntry.objects.count()} entries, unbroken. Last entry {last.at:%Y-%m-%d %H:%M} UTC.")
        if expect:
            self.stdout.write("The hash you wrote down is in the log.")
        self.stdout.write(f"Latest hash, to write down away from this PC:\n{last.hash}")
