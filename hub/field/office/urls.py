from django.urls import path

from field.login import confirm_password

from . import views

app_name = "office"
urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("confirm-password/", confirm_password, name="confirm-password"),
]
