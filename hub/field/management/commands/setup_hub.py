from django.core.management import call_command
from django.core.management.base import BaseCommand

from field import sealing
from field.models import AuditEntry, User


class Command(BaseCommand):
    help = "First-time setup: database, sealing key and the first admin. Safe to run again."

    def handle(self, *args, **options):
        call_command("migrate", verbosity=0)
        try:
            secret = sealing.create_key()
        except sealing.SealError:
            self.stdout.write(f"Sealing key already exists (id {sealing.key_id()}).")
        else:
            AuditEntry.record("hub.key_created", key_id=sealing.key_id())
            self.stdout.write(self.style.WARNING(
                "\nWRITE THIS KEY ON PAPER AND LOCK IT AWAY.\n"
                "Without it, a broken PC means every photo is lost. It is not shown again.\n"))
            self.stdout.write(f"    {secret}\n\n")
        if not User.objects.filter(role=User.Role.ADMIN).exists():
            self.stdout.write("Create the first admin (the password needs at least 15 characters):")
            call_command("createsuperuser")
            User.objects.filter(is_superuser=True).update(role=User.Role.ADMIN)
