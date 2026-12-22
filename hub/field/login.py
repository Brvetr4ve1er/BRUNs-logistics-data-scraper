"""Office sign-in, and asking for the password again before sensitive actions."""
import time
from functools import wraps

from django import forms
from django.contrib.auth import views as auth
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .models import AuditEntry
from .throttle import Throttle

login_failures = Throttle("login", limit=8, window=900)
address_failures = Throttle("login-address", limit=40, window=900)  # an office may share one address
RECENT_PASSWORD_SECONDS = 600


class LoginView(auth.LoginView):
    template_name = "field/login.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        # serve.py puts the visitor's real address in REMOTE_ADDR.
        self.user_key, self.address = f"user:{request.POST.get('username', '').lower()}", request.META["REMOTE_ADDR"]
        if not (login_failures.allowed(self.user_key) and address_failures.allowed(self.address)):
            form = self.get_form_class()(request)
            return self.render_to_response(self.get_context_data(form=form, locked=True), status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        login_failures.clear(self.user_key)
        response = super().form_valid(form)
        self.request.session["started"] = self.request.session["password_at"] = int(time.time())
        AuditEntry.record("login", user=form.get_user())
        return response

    def form_invalid(self, form):
        login_failures.hit(self.user_key)
        address_failures.hit(self.address)
        AuditEntry.record("login.failed")
        return super().form_invalid(form)


def role_required(check: str, *, recent_password: bool = False):
    """@role_required("can_review") or @role_required("is_hub_admin", recent_password=True)."""
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not getattr(request.user, check, False):
                return HttpResponseForbidden("Your account is not allowed to do this.")
            if recent_password and time.time() - request.session.get("password_at", 0) > RECENT_PASSWORD_SECONDS:
                back = request.get_full_path() if request.method == "GET" else request.headers.get("Referer", "/")
                return redirect(f"/confirm-password/?{_next(back)}")
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


def _next(url: str) -> str:
    from urllib.parse import urlencode
    return urlencode({"next": url})


class PasswordForm(forms.Form):
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}))


def confirm_password(request):
    key = f"user:{request.user.get_username().lower()}"
    form = PasswordForm(request.POST or None)
    locked = not login_failures.allowed(key)
    if request.method == "POST" and not locked and form.is_valid():
        if request.user.check_password(form.cleaned_data["password"]):
            request.session["password_at"] = int(time.time())
            target = request.GET.get("next", "/")
            safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure())
            return redirect(target if safe else "/")
        login_failures.hit(key)
        form.add_error("password", "That password is not right.")
    return render(request, "field/confirm_password.html", {"form": form, "locked": locked},
                  status=429 if locked else 200)
