"""The phone app's own files. They hold no personal data, so they need no login.
Everything the app sends or asks for goes through field/api.py, signed."""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe

STATIC = settings.BASE_DIR / "field" / "static"
TEMPLATES = settings.BASE_DIR / "field" / "templates" / "phone"


def _static_files() -> list[Path]:
    return sorted(p for p in (STATIC / "phone").rglob("*") if p.is_file())


def _version() -> str:
    """Changes whenever any file of the app changes, which is what makes phones update."""
    digest = hashlib.sha256()
    for path in [*_static_files(), *sorted(TEMPLATES.iterdir()), Path(__file__)]:
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:12]


@login_not_required
@require_safe
@cache_control(no_cache=True)
def app(request):
    return render(request, "phone/app.html", {"version": _version()})


@login_not_required
@require_safe
@cache_control(no_cache=True)
def service_worker(request):
    files = [reverse("phone:app"), reverse("phone:manifest"),
             *(static(p.relative_to(STATIC).as_posix()) for p in _static_files())]
    return render(request, "phone/sw.js", {"version": _version(), "files": json.dumps(files)},
                  content_type="text/javascript; charset=utf-8")


@login_not_required
@require_safe
@cache_control(no_cache=True)
def manifest(request):
    home = reverse("phone:app")

    def icon(name, size, purpose):
        return {"src": static(f"phone/{name}"), "sizes": size, "type": "image/png", "purpose": purpose}
    return JsonResponse({
        "id": home, "start_url": home, "scope": home, "display": "standalone", "lang": "fr",
        "name": "Photos de documents", "short_name": "Documents",
        "background_color": "#ffffff", "theme_color": "#0b3d70",
        "icons": [icon("icon-192.png", "192x192", "any"), icon("icon-512.png", "512x512", "any"),
                  icon("icon-512.png", "512x512", "maskable")],
    }, content_type="application/manifest+json")
