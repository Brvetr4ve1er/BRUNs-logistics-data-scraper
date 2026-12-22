from django.contrib import admin
from django.contrib.auth import views as auth
from django.contrib.auth.decorators import login_not_required
from django.urls import include, path

from field.api import api
from field.login import LoginView

api_patterns, api_app, api_namespace = api.urls
for pattern in api_patterns:
    # Phones have no login session: field/api.py checks a signature on every request.
    pattern.callback = login_not_required(pattern.callback)

urlpatterns = [
    path("api/v1/", (api_patterns, api_app, api_namespace)),
    path("m/", include("field.phone.urls")),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("", include("field.office.urls")),
]
