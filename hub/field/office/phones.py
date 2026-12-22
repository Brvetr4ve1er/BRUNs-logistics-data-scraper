"""Phones: who has one, letting a new one in, and shutting a lost one out."""
import segno
from django.conf import settings
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone

from field import devices, sealing
from field.login import role_required
from field.models import AuditEntry, Device, User

from .common import page, posted


@role_required("is_hub_admin")
def phones(request):
    rows = Device.objects.select_related("user").annotate(photos=Count("captures")).order_by("-created_at")
    return page(request, "phones", {
        "active": [d for d in rows if not d.revoked_at], "revoked": [d for d in rows if d.revoked_at], "section": "phones"})


@role_required("is_hub_admin", recent_password=True)
def new_code(request):
    people = User.objects.filter(is_active=True).order_by("username")
    context = {"people": people, "section": "phones", "chosen": request.GET.get("user", "")}
    if request.method == "POST":
        owner = posted(request, "user", people)
        code = devices.create_code(owner, request.user)
        link = f"{settings.PUBLIC_URL}/m/#enrol={code}&key={sealing.key_id()}"
        # Shown on this answer only. The hub keeps nothing but a hash of the code.
        context |= {"code": code, "owner": owner, "expires": timezone.now() + devices.CODE_LIFETIME,
                    "qr": segno.make(link, micro=False).svg_data_uri(scale=7, dark="#000", light="#fff"),
                    "address": f"{settings.PUBLIC_URL}/m/", "key_id": sealing.key_id()}
    return page(request, "phone_code", context)


@role_required("is_hub_admin", recent_password=True)
def revoke(request, pk):
    device = get_object_or_404(Device.objects.select_related("user"), pk=pk)
    if request.method == "POST":
        if Device.objects.filter(pk=pk, revoked_at=None).update(revoked_at=timezone.now()):
            AuditEntry.record("phone.revoked", user=request.user, device=device, obj=device)
        messages.success(request, "That phone is shut out. It can no longer send or see anything.")
        return redirect("office:phones")
    return page(request, "confirm", {
        "section": "phones", "title": "Shut out this phone?", "button": "Shut out this phone", "back": "/phones/",
        "lines": [f"{device.name}, used by {device.user.get_username()}.",
                  "Photos on it that were not sent yet can no longer be sent. If the phone is not lost, send them first."]})
