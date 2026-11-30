"""Masters module overview (moved from the main dashboard, decision D11)."""

from apps.accounts.permissions import can
from apps.core.registry import overview_section
from apps.suppliers.models import Supplier

from .models import Category, Product, StockStatus


@overview_section("masters", order=10)
def masters_summary(request):
    if not can(request.user, "product.view"):
        return None
    products = Product.objects.filter(is_active=True)
    context = {
        "products": products.count(),
        "categories": Category.objects.filter(is_active=True).count(),
        "suppliers": Supplier.objects.filter(is_active=True).count(),
        "low": products.with_stock_status(StockStatus.LOW).count(),
        "out": products.with_stock_status(StockStatus.OUT).count(),
    }
    return {"title": "Master data", "template": "overview/masters.html", "context": context}
