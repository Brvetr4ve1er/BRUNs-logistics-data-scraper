"""Admin site: accounts and phones. Documents are handled in the office pages."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AuditEntry, Job, User

admin.site.site_header = admin.site.site_title = "Hub administration"


@admin.register(User)
class HubUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "is_active")
    fieldsets = (*UserAdmin.fieldsets, ("Hub", {"fields": ("role",)}))
    add_fieldsets = (*UserAdmin.add_fieldsets, ("Hub", {"fields": ("role",)}))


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
