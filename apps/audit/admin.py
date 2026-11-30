from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import ActivityLog


@admin.register(ActivityLog)
class ActivityLogAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "actor_employee_id", "action", "entity_type", "entity_repr", "ip_address")
    list_filter = ("action", "entity_type")
    search_fields = ("actor_employee_id", "entity_repr")
