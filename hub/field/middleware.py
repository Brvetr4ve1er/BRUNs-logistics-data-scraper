import time

from django.conf import settings
from django.contrib.auth import logout


class SessionLimits:
    """End office sessions after an hour idle or twelve hours in total."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = int(time.time())
            started = request.session.setdefault("started", now)
            seen = request.session.get("seen", now)
            if now - started > settings.SESSION_MAX_SECONDS or now - seen > settings.SESSION_IDLE_SECONDS:
                logout(request)
            elif now - request.session.get("seen", 0) > 60:  # at most one write a minute
                request.session["seen"] = now
        return self.get_response(request)
