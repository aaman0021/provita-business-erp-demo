"""Django's developer admin site. Business work happens in the ERP screens, so everything
here is read-only to avoid bypassing business rules (SEC-16)."""

from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import User


@admin.register(User)
class UserAdmin(ReadOnlyAdmin):
    list_display = ("employee_id", "full_name", "role", "department", "is_active", "last_login")
    list_filter = ("role", "is_active")
    search_fields = ("employee_id", "full_name", "email")
    exclude = ("password",)
