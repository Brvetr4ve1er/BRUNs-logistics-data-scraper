from django.core.management.base import BaseCommand

from field import ops


class Command(BaseCommand):
    help = "Say in plain words what is wrong with the hub. Exit code 1 when something is."

    def add_arguments(self, parser):
        parser.add_argument("--only", nargs="+", choices=list(ops.CHECKS), metavar="CHECK",
                            help="Run only these checks: " + ", ".join(ops.CHECKS))
        parser.add_argument("--save", action="store_true", help="Also write last-check.json in the data folder")

    def handle(self, *args, only, save, **options):
        findings = ops.run_checks(only)
        if save:
            ops.save_findings(findings)
        for problem, text in sorted(findings, reverse=True):
            self.stdout.write(self.style.ERROR(f"PROBLEM: {text}") if problem else f"Note: {text}")
        if any(problem for problem, _ in findings):
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS("The hub is healthy."))
