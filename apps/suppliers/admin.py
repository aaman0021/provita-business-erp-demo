from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import Supplier


@admin.register(Supplier)
class SupplierAdmin(ReadOnlyAdmin):
    list_display = ("code", "name", "contact_person", "phone", "is_active")
    search_fields = ("code", "name")
