import signal
import time

from django.core.management.base import BaseCommand

from field import intake, jobs  # noqa: F401 - importing intake registers its jobs


class Command(BaseCommand):
    help = "Open and read incoming photos. Run exactly one, as its own process."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Stop when the queue is empty")

    def handle(self, *args, once, **options):
        self.running = True
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), lambda *_: setattr(self, "running", False))
        while self.running:
            if not jobs.run_one():
                if once:
                    return
                time.sleep(1)
