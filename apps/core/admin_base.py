"""Base class for Django-admin registrations: everything is read-only so the developer admin site
cannot bypass business rules (SEC-16)."""

from django.contrib import admin


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
