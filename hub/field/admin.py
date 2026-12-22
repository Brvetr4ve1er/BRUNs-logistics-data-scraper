"""Admin site: accounts and phones. Documents are handled in the office pages."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuditEntry, Job, User

admin.site.site_header = admin.site.site_title = "Hub administration"


@admin.register(User)
class HubUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "is_active", "last_login")
    list_filter = ("role", "is_active")
    filter_horizontal = ()
    fieldsets = (
        (None, {"fields": ("username", "password", "role")}),
        ("Person", {"fields": ("first_name", "last_name")}),
        ("Access", {"fields": ("is_active",), "description": "Untick when someone leaves. "
                    "Their phones and sessions stop working at once, and their past work stays on record."}),
    )
    add_fieldsets = ((None, {"fields": ("username", "role", "usable_password", "password1", "password2")}),)

    def has_delete_permission(self, request, obj=None):
        return False  # deactivate instead: the record of who did what must keep its names

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditEntry.record("account.changed" if change else "account.created", user=request.user, obj=obj,
                          fields=[f for f in form.changed_data if "password" not in f], role=obj.role)

    def log_change(self, request, obj, message):  # also reached when a password is reset
        AuditEntry.record("account.saved", user=request.user, obj=obj)
        return super().log_change(request, obj, message)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditEntry)
class AuditAdmin(ReadOnlyAdmin):
    list_display = ("at", "actor", "action", "object_type", "object_id")
    list_filter = ("action",)
    date_hierarchy = "at"


@admin.register(Job)
class JobAdmin(ReadOnlyAdmin):
    list_display = ("key", "state", "attempts", "created_at", "finished_at")
    list_filter = ("state", "kind")
