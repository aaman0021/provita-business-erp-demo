"""Procurement module overview and sidebar badges (moved from the dashboard/sidebar, decision D11)."""

from django.db.models import Count, Q

from apps.accounts.permissions import can
from apps.core.registry import badge_provider, deactivation_guard, overview_section

from .models import OPEN_STATUSES, RECEIVABLE_STATUSES, POStatus, PurchaseOrder


@overview_section("procurement", order=10)
def procurement_summary(request):
    if not can(request.user, "purchase.view"):
        return None
    stats = PurchaseOrder.objects.aggregate(
        awaiting_approval=Count("id", filter=Q(status=POStatus.SUBMITTED)),
        awaiting_receipt=Count("id", filter=Q(status__in=RECEIVABLE_STATUSES)),
        my_drafts=Count("id", filter=Q(created_by=request.user, status__in=[POStatus.DRAFT, POStatus.REJECTED])),
    )
    stats["can_approve"] = can(request.user, "purchase.approve")
    return {"title": "Purchase orders", "template": "overview/procurement.html", "context": stats}


@badge_provider
def purchasing_badges(user):
    if not can(user, "purchase.view"):
        return {}
    by_status = dict(PurchaseOrder.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    counts = {}
    if can(user, "purchase.approve"):
        counts["purchasing:po_approvals"] = by_status.get(POStatus.SUBMITTED, 0)
        counts["purchasing:po_list"] = counts["purchasing:po_approvals"]  # the "Purchase Order" menu
    if can(user, "purchase.receive"):
        counts["purchasing:grn_list"] = sum(by_status.get(s, 0) for s in RECEIVABLE_STATUSES)
    return counts


# --- BR-09: products and suppliers on an open purchase order cannot be deactivated -----------------


@deactivation_guard("catalog.Product")
def product_on_open_po(product):
    numbers = sorted(
        set(
            product.po_lines.filter(purchase_order__status__in=OPEN_STATUSES).values_list(
                "purchase_order__po_number", flat=True
            )
        )
    )
    if numbers:
        return (
            f"{product.sku} is on open purchase order(s) {', '.join(numbers)}. "
            "Receive, close or cancel them first (BR-09)."
        )
    return None


@deactivation_guard("suppliers.Supplier")
def supplier_has_open_po(supplier):
    numbers = sorted(supplier.purchase_orders.filter(status__in=OPEN_STATUSES).values_list("po_number", flat=True))
    if numbers:
        return (
            f"{supplier.code} has open purchase order(s) {', '.join(numbers)}. "
            "Receive, close or cancel them first (BR-09)."
        )
    return None
