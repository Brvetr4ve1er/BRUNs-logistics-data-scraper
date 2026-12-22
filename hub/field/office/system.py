"""How the hub itself is doing."""
import shutil
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Min, Sum
from django.utils import timezone
from django.views.decorators.http import require_GET

from field.login import role_required
from field.models import AuditEntry, Capture, Job

from .common import page

JOB_NAMES = {"open": "Opening a photo", "read": "Reading a document"}
LATE = timedelta(minutes=3)


@role_required("is_hub_admin")
@require_GET
def system(request):
    now = timezone.now()
    states = dict(Job.objects.values_list("state").annotate(n=Count("pk")))
    due = Job.objects.filter(state=Job.State.QUEUED, run_after__lte=now).aggregate(oldest=Min("run_after"))["oldest"]
    working = Job.objects.filter(state=Job.State.RUNNING, lease_until__gte=now).exists()
    failed = list(Job.objects.filter(state=Job.State.FAILED).order_by("-finished_at")[:50])
    for job in failed:
        job.what = JOB_NAMES.get(job.kind, job.kind)
        # The full error can quote a document, so only its kind is shown.
        job.reason = job.error.strip().splitlines()[-1].split(":")[0] if job.error.strip() else ""
    disk = shutil.disk_usage(settings.DATA_DIR)
    last = AuditEntry.objects.order_by("-pk").first()
    return page(request, "system", {
        "section": "system", "queued": states.get("queued", 0), "running": states.get("running", 0),
        "failed_count": states.get("failed", 0), "failed": failed, "working": working,
        "stalled": bool(due and now - due > LATE and not working), "oldest": due,
        "last_finished": Job.objects.aggregate(at=Max("finished_at"))["at"],
        "disk": disk, "disk_low": disk.free < max(5 * 1024 ** 3, disk.total * 0.1),
        "photos": Capture.objects.aggregate(n=Count("pk"), size=Sum("size")),
        "last_entry": last, "broken": AuditEntry.first_broken()})
