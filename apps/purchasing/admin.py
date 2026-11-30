from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import GoodsReceipt, PurchaseOrder


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(ReadOnlyAdmin):
    list_display = ("po_number", "supplier", "status", "order_date", "created_by")
    list_filter = ("status",)


@admin.register(GoodsReceipt)
class GoodsReceiptAdmin(ReadOnlyAdmin):
    list_display = ("grn_number", "purchase_order", "received_date", "received_by")
