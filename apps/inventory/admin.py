from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import StockMovement


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "product", "movement_type", "quantity", "balance_after", "reason", "performed_by")
    list_filter = ("movement_type", "reason")
