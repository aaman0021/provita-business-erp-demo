"""Inventory module overview and sidebar badge (moved from the dashboard/sidebar, decision D11)."""

from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum

from apps.accounts.permissions import can
from apps.catalog.models import Product, StockStatus
from apps.core.registry import badge_provider, overview_section

from .models import StockMovement


@overview_section("inventory", order=10)
def stock_summary(request):
    if not can(request.user, "stock.view"):
        return None
    active = Product.objects.filter(is_active=True)
    context = {
        "items": active.count(),
        "ok": active.with_stock_status(StockStatus.OK).count(),
        "low": active.with_stock_status(StockStatus.LOW).count(),
        "out": active.with_stock_status(StockStatus.OUT).count(),
        "show_value": can(request.user, "finance.view"),
        "urgent": active.filter(reorder_level__gt=0, quantity_on_hand__lte=F("reorder_level"))
        .select_related("category")
        .order_by("quantity_on_hand", "sku")[:5],
        "recent": StockMovement.objects.select_related("product", "performed_by")[:5],
    }
    if context["show_value"]:
        value = ExpressionWrapper(F("quantity_on_hand") * F("cost_price"), output_field=DecimalField())
        context["value"] = active.aggregate(total=Sum(value))["total"] or 0
    return {"title": "Stock", "template": "overview/inventory.html", "context": context}


@badge_provider
def low_stock_badge(user):
    if not can(user, "stock.view"):
        return {}
    count = Product.objects.filter(
        Q(is_active=True) & (Q(quantity_on_hand=0) | Q(reorder_level__gt=0, quantity_on_hand__lte=F("reorder_level")))
    ).count()
    return {"inventory:stock_levels": count}
