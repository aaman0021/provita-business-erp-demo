from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import StoreIssue, StoreRequisition


@admin.register(StoreRequisition)
class StoreRequisitionAdmin(ReadOnlyAdmin):
    list_display = ("sr_number", "department", "status", "created_by", "created_at")
    list_filter = ("status",)


@admin.register(StoreIssue)
class StoreIssueAdmin(ReadOnlyAdmin):
    list_display = ("issue_number", "requisition", "issued_date", "issued_by")
