import sys

from django.core.management.base import BaseCommand, CommandError

from field import ops, sealing


class Command(BaseCommand):
    help = "Prove that a restored hub works: database, audit log, every photo present, and a sample opened."

    def add_arguments(self, parser):
        parser.add_argument("--paper-key", action="store_true",
                            help="First type the key from the paper. It is installed if this hub has none; "
                                 "otherwise it is only compared, which proves the paper is right.")
        parser.add_argument("--sample", type=int, default=20, help="Photos to open (default 20)")
        parser.add_argument("--all", action="store_true", help="Open every photo")

    def handle(self, *args, paper_key, sample, all, **options):
        try:
            if paper_key:
                self.stdout.write("Type the hub key from the paper, then press Enter. Spaces do not matter.")
                key_id, installed = ops.use_paper_key(sys.stdin.readline())
                self.stdout.write(f"Key {key_id} {'installed' if installed else 'on the paper is the right one'}.")
            problems = [text for name in ("database", "key", "audit") for text in self._problems(name)]
            if problems:
                raise ops.OpsError("\n".join(problems))
            if missing := ops.missing_photos():
                raise ops.OpsError(f"{len(missing)} photos are missing or incomplete, for example {missing[0]}.")
            opened = ops.open_sample(None if all else sample)
        except (ops.OpsError, sealing.SealError) as error:
            raise CommandError(str(error)) from error
        total = ops.Capture.objects.count()
        self.stdout.write(f"Database sound. Audit log unbroken. All {total} photo files are present.")
        if opened:
            self.stdout.write(self.style.SUCCESS(f"Opened {opened} photos with key {sealing.key_id()}. The restore works."))
        else:
            self.stdout.write(self.style.WARNING(
                "There are no photos to open, so this did NOT prove that photos can be restored."))

    @staticmethod
    def _problems(name):
        return [text for problem, text in ops.run_checks([name]) if problem]
