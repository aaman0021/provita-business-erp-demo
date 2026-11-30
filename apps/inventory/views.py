from django.contrib import messages
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import redirect, render

from apps.accounts.permissions import can, require_permission
from apps.catalog.models import Product, StockStatus
from apps.core.exceptions import BusinessRuleError
from apps.core.listing import apply_sort
from apps.core.pagination import paginate

from . import services
from .forms import LedgerFilterForm, StockAdjustForm, StockFilterForm, StockIssueForm
from .models import StockMovement

STOCK_SORTS = {
    "sku": "sku",
    "name": "name",
    "category": "category__name",
    "on_hand": "quantity_on_hand",
    "reorder": "reorder_level",
}


def _initial_product(request):
    product_id = request.GET.get("product", "")
    return {"product": product_id} if product_id.isdigit() else {}


@require_permission("stock.view")
def stock_levels(request):
    data = request.GET.copy()
    data.setdefault("status", "active")
    form = StockFilterForm(data)
    products = Product.objects.select_related("category")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            products = products.filter(Q(sku__icontains=q) | Q(name__icontains=q))
        if form.cleaned_data["category"]:
            products = products.filter(category=form.cleaned_data["category"])
        if form.cleaned_data["stock"]:
            products = products.with_stock_status(form.cleaned_data["stock"])
        if form.cleaned_data["status"] == "active":
            products = products.filter(is_active=True)
        elif form.cleaned_data["status"] == "inactive":
            products = products.filter(is_active=False)
        if warehouse := form.cleaned_data["warehouse"]:
            # Items held in this warehouse, with the quantity there (shown instead of the total).
            products = products.filter(balances__warehouse=warehouse, balances__quantity__gt=0).annotate(
                in_warehouse=Sum("balances__quantity", filter=Q(balances__warehouse=warehouse))
            )

    active = Product.objects.filter(is_active=True)
    summary = {
        "items": active.count(),
        "ok": active.with_stock_status(StockStatus.OK).count(),
        "low": active.with_stock_status(StockStatus.LOW).count(),
        "out": active.with_stock_status(StockStatus.OUT).count(),
    }
    can_see_finance = can(request.user, "finance.view")
    if can_see_finance:
        value = ExpressionWrapper(F("quantity_on_hand") * F("cost_price"), output_field=DecimalField())
        summary["value"] = active.aggregate(total=Sum(value))["total"] or 0

    products, sort = apply_sort(request, products, STOCK_SORTS, "sku")
    return render(
        request,
        "inventory/stock_levels.html",
        {
            "page": paginate(request, products),
            "filter_form": form,
            "sort": sort,
            "summary": summary,
            "can_see_finance": can_see_finance,
            "can_issue": can(request.user, "stock.issue"),
            "can_adjust": can(request.user, "stock.adjust"),
            "can_transfer": can(request.user, "stock.transfer"),
            "warehouse": form.cleaned_data.get("warehouse") if form.is_valid() else None,
        },
    )


@require_permission("stock.issue")
def stock_issue(request):
    form = StockIssueForm(request.POST or None, initial=_initial_product(request))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            movement = services.issue_stock(
                actor=request.user,
                product=data["product"],
                quantity=data["quantity"],
                reason=data["reason"],
                note=data["note"],
                warehouse=data["warehouse"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"{movement.reference}: issued {data['quantity']} {movement.product.unit} of "
                f"{movement.product.sku} from {movement.warehouse.name}. New balance: {movement.balance_after} "
                f"({movement.warehouse.code}: {movement.warehouse_balance_after}).",
            )
            return redirect("inventory:stock_issue")
    return render(request, "inventory/stock_issue.html", {"form": form, "recent": _recent(request, "ISSUE")})


@require_permission("stock.adjust")
def stock_adjust(request):
    form = StockAdjustForm(request.POST or None, initial=_initial_product(request))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            movement = services.adjust_stock(
                actor=request.user,
                product=data["product"],
                direction=data["direction"],
                quantity=data["quantity"],
                reason=data["reason"],
                note=data["note"],
                warehouse=data["warehouse"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"{movement.reference}: {movement.product.sku} adjusted by {movement.quantity:+d} in "
                f"{movement.warehouse.name}. New balance: {movement.balance_after} "
                f"({movement.warehouse.code}: {movement.warehouse_balance_after}).",
            )
            return redirect("inventory:stock_adjust")
    return render(request, "inventory/stock_adjust.html", {"form": form, "recent": _recent(request, "ADJUST")})


def _recent(request, kind):
    """The last few movements of this kind, shown beside the form."""
    movements = StockMovement.objects.select_related("product", "performed_by")
    if kind == "ISSUE":
        movements = movements.filter(movement_type="ISSUE")
    else:
        movements = movements.filter(movement_type__in=["ADJUSTMENT_IN", "ADJUSTMENT_OUT"])
    return movements[:6]


@require_permission("stock.view")
def stock_ledger(request):
    form = LedgerFilterForm(request.GET or None)
    movements = StockMovement.objects.select_related("product", "performed_by", "warehouse")
    if form.is_valid():
        data = form.cleaned_data
        if data["warehouse"]:
            movements = movements.filter(warehouse=data["warehouse"])
        q = data["q"].strip()
        if q:
            movements = movements.filter(Q(product__sku__icontains=q) | Q(product__name__icontains=q))
        if data["movement_type"]:
            movements = movements.filter(movement_type=data["movement_type"])
        if data["reason"]:
            movements = movements.filter(reason=data["reason"])
        if data["date_from"]:
            movements = movements.filter(created_at__date__gte=data["date_from"])
        if data["date_to"]:
            movements = movements.filter(created_at__date__lte=data["date_to"])
    elif form.is_bound:
        movements = movements.none()
    return render(request, "inventory/stock_ledger.html", {"page": paginate(request, movements), "filter_form": form})
