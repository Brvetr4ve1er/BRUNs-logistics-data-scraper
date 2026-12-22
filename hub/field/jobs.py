"""A small job queue in the hub's own database.

A running job holds a lease. If the worker is killed or the power fails, the
lease runs out and the job starts again. After MAX_ATTEMPTS it is set aside so
one bad file cannot block the others. Handlers must therefore be safe to repeat.
"""
import logging
import threading
import traceback
from datetime import timedelta
from typing import Callable

from django.db import close_old_connections, connection, transaction
from django.db.models import Case, Q, Value, When
from django.utils import timezone

from .models import Job

log = logging.getLogger(__name__)
LEASE = timedelta(seconds=60)
MAX_ATTEMPTS = 3

_handlers: dict[str, Callable[[dict], None]] = {}
_give_up: dict[str, Callable[[dict, str], None]] = {}


def handler(kind: str, on_give_up: Callable[[dict, str], None] | None = None):
    def register(function):
        _handlers[kind] = function
        if on_give_up:
            _give_up[kind] = on_give_up
        return function
    return register


def enqueue(kind: str, key: str, payload: dict | None = None, *, again: bool = False) -> None:
    """Queue work once per key. again=True re-queues finished or failed work."""
    job, created = Job.objects.get_or_create(key=key, defaults={"kind": kind, "payload": payload or {}})
    if again and not created:
        Job.objects.filter(pk=job.pk, state__in=[Job.State.DONE, Job.State.FAILED]).update(
            state=Job.State.QUEUED, attempts=0, run_after=timezone.now(), error="", finished_at=None,
            payload=payload or {})


def claim() -> Job | None:
    """Take the next due job, including one whose worker died."""
    now = timezone.now()
    with transaction.atomic():
        due = Job.objects.filter(Q(state=Job.State.QUEUED, run_after__lte=now)
                                 | Q(state=Job.State.RUNNING, lease_until__lt=now))
        # Opening a photo takes a moment and makes it visible in the office;
        # reading one can take minutes. So a new photo never waits behind reading.
        job = due.order_by(Case(When(kind="open", then=Value(0)), default=Value(1)), "run_after", "id").first()
        if job is None:
            return None
        job.state = Job.State.RUNNING
        job.attempts += 1
        job.lease_until = now + LEASE
        job.save(update_fields=["state", "attempts", "lease_until"])
        return job


def _keep_lease(job: Job, stop: threading.Event) -> None:
    while not stop.wait(LEASE.total_seconds() / 3):
        try:
            Job.objects.filter(pk=job.pk, state=Job.State.RUNNING, attempts=job.attempts).update(
                lease_until=timezone.now() + LEASE)
        except Exception:
            log.exception("could not renew lease for %s", job.key)
        finally:
            connection.close()


def run_one() -> bool:
    """Run the next job. False when there is nothing to do."""
    close_old_connections()
    job = claim()
    if job is None:
        return False
    if job.attempts > MAX_ATTEMPTS:  # it took the worker down every time
        _finish(job, "The worker stopped while reading this, repeatedly.", give_up=True)
        return True
    stop = threading.Event()
    lease = threading.Thread(target=_keep_lease, args=(job, stop), daemon=True)
    lease.start()
    try:
        _handlers[job.kind](job.payload)
    except Exception as error:
        log.warning("job %s failed (attempt %s): %s", job.key, job.attempts, type(error).__name__)
        _finish(job, traceback.format_exc(limit=5), give_up=job.attempts >= MAX_ATTEMPTS)
    else:
        _finish(job)
    finally:
        stop.set()
        lease.join(timeout=5)
    return True


def _finish(job: Job, error: str = "", give_up: bool = False) -> None:
    now = timezone.now()
    # Only while we still own the job: a lost lease means someone else has it.
    mine = Job.objects.filter(pk=job.pk, state=Job.State.RUNNING, attempts=job.attempts)
    if not error:
        mine.update(state=Job.State.DONE, finished_at=now, lease_until=None, error="")
    elif give_up:
        if mine.update(state=Job.State.FAILED, finished_at=now, lease_until=None, error=error):
            if on_give_up := _give_up.get(job.kind):
                on_give_up(job.payload, error)
    else:
        mine.update(state=Job.State.QUEUED, lease_until=None, error=error,
                    run_after=now + timedelta(seconds=10 * 4 ** (job.attempts - 1)))
