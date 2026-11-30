"""Screens for stock transfers, putaway and damage reports (Inventory, week 1 of the structure plan).

Thin views: the rules (warehouses, stock available, approval policy, who may approve) live in
services.py; every view checks its permission on the server.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import ApprovalDocument
from apps.accounts.permissions import can, require_permission
from apps.accounts.services import approval_rule, ensure_can_approve
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services
from .forms import DamageForm, DecisionForm, TransferForm, TransferLineFormSet
from .models import DocStatus, StockBalance, StockDamage, StockTransfer, TransferKind, Warehouse, WarehouseKind


def _may_approve(user, document_type, value, created_by_id) -> bool:
    try:
        ensure_can_approve(user, document_type, value, created_by_id)
    except PermissionDenied:
        return False
    return True


def _status_counts(queryset):
    return dict(queryset.values_list("status").annotate(n=Count("id")).values_list("status", "n"))


# --- Transfers and putaway ---------------------------------------------------------------------


def _transfer_list(request, kind, title, template):
    transfers = StockTransfer.objects.filter(kind=kind).select_related("from_warehouse", "to_warehouse", "created_by")
    status = request.GET.get("status", "")
    counts = _status_counts(transfers)
    if status in DocStatus.values:
        transfers = transfers.filter(status=status)
    transfers = transfers.annotate(units=Sum("lines__quantity"), line_count=Count("lines")).order_by(
        "-created_at", "-id"
    )
    context = {
        "page": paginate(request, transfers),
        "title": title,
        "kind": kind,
        "status": status,
        "status_counts": [(s, label, counts.get(s, 0)) for s, label in DocStatus.choices],
        "can_create": can(request.user, "stock.transfer"),
    }
    if kind == TransferKind.PUTAWAY:
        context["waiting"] = (
            StockBalance.objects.filter(warehouse__kind=WarehouseKind.RECEIVING, quantity__gt=0)
            .select_related("warehouse", "product")
            .order_by("warehouse__name", "product__sku")
        )
    return render(request, template, context)


@require_permission("stock.view")
def transfer_list(request):
    return _transfer_list(request, TransferKind.TRANSFER, "Stock transfers", "inventory/transfer_list.html")


@require_permission("stock.view")
def putaway_list(request):
    return _transfer_list(request, TransferKind.PUTAWAY, "Stock putaway", "inventory/transfer_list.html")


def _transfer_form(request, kind):
    putaway = kind == TransferKind.PUTAWAY
    initial_lines = None
    initial = {}
    if putaway and not request.POST:
        # Start from what is waiting in the chosen (or first) receiving area.
        source = Warehouse.objects.filter(kind=WarehouseKind.RECEIVING, is_active=True)
        chosen = request.GET.get("from", "")
        source = source.filter(pk=int(chosen)).first() if chosen.isdigit() else source.order_by("name").first()
        if source is not None:
            initial["from_warehouse"] = source
            initial_lines = [
                {"product": b.product_id, "quantity": b.quantity}
                for b in StockBalance.objects.filter(warehouse=source, quantity__gt=0).order_by("product__sku")
            ] or None
    header = TransferForm(request.POST or None, initial=initial, putaway=putaway)
    lines = TransferLineFormSet(request.POST or None, prefix="lines", initial=initial_lines)
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        data = header.cleaned_data
        try:
            transfer = services.create_transfer(
                actor=request.user,
                kind=kind,
                from_warehouse=data["from_warehouse"],
                to_warehouse=data["to_warehouse"],
                lines=lines.line_data(),
                transfer_date=data["transfer_date"],
                reference=data["reference"],
                note=data["note"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            if transfer.status == DocStatus.POSTED:
                messages.success(request, f"{transfer} posted: the stock is now in {transfer.to_warehouse.name}.")
            else:
                messages.success(
                    request, f"{transfer} saved and sent for approval. The stock moves once it is approved."
                )
            return redirect("inventory:transfer_detail", pk=transfer.pk)
    return render(
        request, "inventory/transfer_form.html", {"header": header, "lines": lines, "kind": kind, "putaway": putaway}
    )


@require_permission("stock.transfer")
def transfer_create(request):
    return _transfer_form(request, TransferKind.TRANSFER)


@require_permission("stock.transfer")
def putaway_create(request):
    return _transfer_form(request, TransferKind.PUTAWAY)


@require_permission("stock.view")
def transfer_detail(request, pk):
    transfer = get_object_or_404(
        StockTransfer.objects.select_related("from_warehouse", "to_warehouse", "created_by", "decided_by"), pk=pk
    )
    lines = transfer.lines.select_related("product", "out_movement", "in_movement")
    value = sum((line.product.cost_price * line.quantity for line in lines), 0)
    return render(
        request,
        "inventory/transfer_detail.html",
        {
            "transfer": transfer,
            "lines": lines,
            "can_decide": transfer.status == DocStatus.PENDING
            and _may_approve(request.user, ApprovalDocument.STOCK_TRANSFER, value, transfer.created_by_id),
            "timeline": ActivityLog.objects.filter(entity_type="StockTransfer", entity_id=str(transfer.pk)).order_by(
                "created_at"
            ),
            "decision_form": DecisionForm(),
        },
    )


@require_POST
@require_permission("stock.view")
def transfer_decide(request, pk, decision):
    transfer = get_object_or_404(StockTransfer, pk=pk)
    try:
        if decision == "approve":
            services.approve_transfer(actor=request.user, transfer=transfer, request=request)
            messages.success(request, f"{transfer} approved and posted.")
        else:
            services.reject_transfer(
                actor=request.user, transfer=transfer, reason=request.POST.get("reason", ""), request=request
            )
            messages.success(request, f"{transfer} rejected.")
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    return redirect("inventory:transfer_detail", pk=transfer.pk)


# --- Damage reports ---------------------------------------------------------------------------------


@require_permission("stock.view")
def damage_list(request):
    damages = StockDamage.objects.select_related("warehouse", "product", "created_by")
    status = request.GET.get("status", "")
    counts = _status_counts(damages)
    if status in DocStatus.values:
        damages = damages.filter(status=status)
    q = (request.GET.get("q") or "").strip()[:100]
    if q:
        damages = damages.filter(Q(number__icontains=q) | Q(product__sku__icontains=q) | Q(product__name__icontains=q))
    needed, role = approval_rule(ApprovalDocument.STOCK_DAMAGE, 0)
    return render(
        request,
        "inventory/damage_list.html",
        {
            "page": paginate(request, damages),
            "status": status,
            "q": q,
            "status_counts": [(s, label, counts.get(s, 0)) for s, label in DocStatus.choices],
            "can_create": can(request.user, "stock.damage"),
            "approval_needed": needed,
        },
    )


@require_permission("stock.damage")
def damage_create(request):
    form = DamageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            damage = services.report_damage(
                actor=request.user,
                warehouse=data["warehouse"],
                product=data["product"],
                quantity=data["quantity"],
                reason=data["reason"],
                note=data["note"],
                damage_date=data["damage_date"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            if damage.status == DocStatus.POSTED:
                messages.success(request, f"{damage} posted: {damage.quantity} {damage.product.unit} written off.")
            else:
                messages.success(
                    request, f"{damage} recorded and sent for approval. Stock is written off once approved."
                )
            return redirect("inventory:damage_detail", pk=damage.pk)
    return render(request, "inventory/damage_form.html", {"form": form})


@require_permission("stock.view")
def damage_detail(request, pk):
    damage = get_object_or_404(
        StockDamage.objects.select_related("warehouse", "product", "created_by", "decided_by", "movement"), pk=pk
    )
    return render(
        request,
        "inventory/damage_detail.html",
        {
            "damage": damage,
            "can_decide": damage.status == DocStatus.PENDING
            and _may_approve(request.user, ApprovalDocument.STOCK_DAMAGE, damage.value, damage.created_by_id),
            "can_see_finance": can(request.user, "finance.view"),
            "timeline": ActivityLog.objects.filter(entity_type="StockDamage", entity_id=str(damage.pk)).order_by(
                "created_at"
            ),
            "decision_form": DecisionForm(),
        },
    )


@require_POST
@require_permission("stock.view")
def damage_decide(request, pk, decision):
    damage = get_object_or_404(StockDamage, pk=pk)
    try:
        if decision == "approve":
            services.approve_damage(actor=request.user, damage=damage, request=request)
            messages.success(request, f"{damage} approved: stock written off.")
        else:
            services.reject_damage(
                actor=request.user, damage=damage, reason=request.POST.get("reason", ""), request=request
            )
            messages.success(request, f"{damage} rejected.")
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    return redirect("inventory:damage_detail", pk=damage.pk)
