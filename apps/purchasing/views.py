from django.contrib import messages
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, ensure_can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.listing import apply_sort
from apps.core.pagination import paginate

from . import procurement, services
from .forms import POFilterForm, POHeaderForm, POLineFormSet, ReasonForm, ReceiveForm
from .models import RECEIVABLE_STATUSES, GoodsReceipt, POStatus, PurchaseInvoice, PurchaseOrder

PO_SORTS = {"number": "po_number", "date": "order_date", "supplier": "supplier__name", "status": "status"}


def _with_totals(queryset):
    line_value = ExpressionWrapper(F("lines__quantity_ordered") * F("lines__unit_cost"), output_field=DecimalField())
    return queryset.annotate(total_value=Sum(line_value), line_count=Count("lines", distinct=True))


# --- Lists ------------------------------------------------------------------------------------


def _po_list(request, *, title, subtitle, fixed_status=None):
    form = POFilterForm(request.GET or None)
    pos = _with_totals(PurchaseOrder.objects.select_related("supplier", "created_by"))
    if fixed_status:
        pos = pos.filter(status=fixed_status)
    if form.is_valid():
        data = form.cleaned_data
        q = data["q"].strip()
        if q:
            pos = pos.filter(Q(po_number__icontains=q) | Q(supplier__name__icontains=q))
        if data["status"] and not fixed_status:
            pos = pos.filter(status=data["status"])
        if data["supplier"]:
            pos = pos.filter(supplier=data["supplier"])
        if data["date_from"]:
            pos = pos.filter(order_date__gte=data["date_from"])
        if data["date_to"]:
            pos = pos.filter(order_date__lte=data["date_to"])
    elif form.is_bound:
        pos = pos.none()
    pos, sort = apply_sort(request, pos, PO_SORTS, "-date")
    counts = dict(PurchaseOrder.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    return render(
        request,
        "purchasing/po_list.html",
        {
            "page": paginate(request, pos),
            "filter_form": form,
            "sort": sort,
            "title": title,
            "subtitle": subtitle,
            "fixed_status": fixed_status,
            "status_counts": [(s, label, counts.get(s, 0)) for s, label in POStatus.choices],
            "can_create": can(request.user, "purchase.create"),
            "can_see_finance": can(request.user, "finance.view"),
        },
    )


@require_permission("purchase.view")
def po_list(request):
    return _po_list(request, title="Purchase orders", subtitle="Every purchase order and where it stands.")


@require_permission("purchase.approve")
def po_approvals(request):
    return _po_list(
        request,
        title="Waiting for approval",
        subtitle="Submitted purchase orders. Managers cannot approve orders they created themselves.",
        fixed_status=POStatus.SUBMITTED,
    )


# --- Create / edit ----------------------------------------------------------------------------


def _initial_lines(po):
    return [
        {"product": line.product_id, "quantity": line.quantity_ordered, "unit_cost": line.unit_cost}
        for line in po.lines.all()
    ]


@require_permission("purchase.create")
def po_create(request):
    header = POHeaderForm(request.POST or None)
    lines = POLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        try:
            po = services.create_po(actor=request.user, lines=lines.line_data(), request=request, **header.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{po} saved as a draft. Submit it when it is ready for approval.")
            return redirect("purchasing:po_detail", pk=po.pk)
    return render(request, "purchasing/po_form.html", {"header": header, "lines": lines, "is_new": True})


@require_permission("purchase.edit_draft")
def po_update(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    ensure_can(request.user, "purchase.edit_draft", po)
    if po.status != POStatus.DRAFT:
        messages.error(request, f"{po} is {po.get_status_display().lower()} and can no longer be edited.")
        return redirect("purchasing:po_detail", pk=po.pk)
    header = POHeaderForm(request.POST or None, instance=po)
    lines = POLineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else _initial_lines(po))
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        try:
            services.update_po(
                actor=request.user, po=po, lines=lines.line_data(), request=request, **header.cleaned_data
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{po} updated.")
            return redirect("purchasing:po_detail", pk=po.pk)
    return render(request, "purchasing/po_form.html", {"header": header, "lines": lines, "po": po, "is_new": False})


# --- Detail and actions -------------------------------------------------------------------------


@require_permission("purchase.view")
def po_detail(request, pk):
    po = get_object_or_404(
        PurchaseOrder.objects.select_related("supplier", "created_by", "decided_by", "closed_by"), pk=pk
    )
    lines = po.lines.select_related("product")
    receipts = po.receipts.select_related("received_by").prefetch_related("lines")
    timeline = ActivityLog.objects.filter(entity_type="PurchaseOrder", entity_id=str(po.pk)).order_by("created_at")
    return render(
        request,
        "purchasing/po_detail.html",
        {
            "po": po,
            "lines": lines,
            "receipts": receipts,
            "timeline": timeline,
            "actions": services.allowed_actions(request.user, po),
            "reason_form": ReasonForm(),
            "can_see_finance": can(request.user, "finance.view"),
            "is_own_po": po.created_by_id == request.user.pk,
        },
    )


def _run(request, pk, action, *, needs_reason=False, success=""):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    _, _, permission = services.TRANSITIONS[action]
    ensure_can(request.user, permission, po)
    kwargs = {"actor": request.user, "po": po, "request": request}
    if needs_reason:
        form = ReasonForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Please give a reason.")
            return redirect("purchasing:po_detail", pk=po.pk)
        kwargs["reason"] = form.cleaned_data["reason"]
    try:
        getattr(services, f"{action}_po")(**kwargs)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, success.format(po=po))
    return redirect("purchasing:po_detail", pk=po.pk)


@require_POST
@require_permission("purchase.submit")
def po_submit(request, pk):
    return _run(request, pk, "submit", success="{po} submitted for approval.")


@require_POST
@require_permission("purchase.approve")
def po_approve(request, pk):
    return _run(request, pk, "approve", success="{po} approved. Goods can now be received against it.")


@require_POST
@require_permission("purchase.approve")
def po_reject(request, pk):
    return _run(request, pk, "reject", needs_reason=True, success="{po} rejected.")


@require_POST
@require_permission("purchase.edit_draft")
def po_revise(request, pk):
    return _run(request, pk, "revise", success="{po} reopened as a draft. Correct it and submit again.")


@require_POST
@require_permission("purchase.cancel")
def po_cancel(request, pk):
    return _run(request, pk, "cancel", needs_reason=True, success="{po} cancelled.")


@require_POST
@require_permission("purchase.close")
def po_close(request, pk):
    return _run(
        request, pk, "close", needs_reason=True, success="{po} closed. Outstanding quantities will not be received."
    )


@require_POST
@require_permission("purchase.edit_draft")
def po_delete(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    ensure_can(request.user, "purchase.edit_draft", po)
    label = str(po)
    try:
        services.delete_draft(actor=request.user, po=po, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("purchasing:po_detail", pk=po.pk)
    messages.success(request, f"Draft {label} deleted.")
    return redirect("purchasing:po_list")


# --- Goods receipts ---------------------------------------------------------------------------


@require_permission("purchase.receive")
def grn_create(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related("supplier"), pk=pk)
    if po.status not in RECEIVABLE_STATUSES:
        messages.error(request, f"{po} is {po.get_status_display().lower()}; goods cannot be received against it.")
        return redirect("purchasing:po_detail", pk=po.pk)
    form = ReceiveForm(request.POST or None, po=po)
    if request.method == "POST" and form.is_valid():
        try:
            receipt = services.receive_goods(
                actor=request.user,
                po=po,
                quantities=form.quantities(),
                received_date=form.cleaned_data["received_date"],
                warehouse=form.cleaned_data["warehouse"],
                request=request,
                **form.delivery(),
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{receipt} posted: stock updated for {receipt.lines.count()} product(s).")
            return redirect("purchasing:grn_detail", pk=receipt.pk)
    return render(request, "purchasing/grn_form.html", {"po": po, "form": form})


@require_permission("purchase.view")
def grn_list(request):
    awaiting = _with_totals(
        PurchaseOrder.objects.filter(status__in=RECEIVABLE_STATUSES).select_related("supplier")
    ).order_by("expected_date", "order_date")
    q = (request.GET.get("q") or "").strip()[:100]
    receipts = (
        GoodsReceipt.objects.select_related("purchase_order__supplier", "received_by")
        .annotate(units=Sum("lines__quantity"), line_count=Count("lines"))
        .order_by("-created_at", "-id")
    )
    if q:
        receipts = receipts.filter(
            Q(grn_number__icontains=q)
            | Q(purchase_order__po_number__icontains=q)
            | Q(purchase_order__supplier__name__icontains=q)
            | Q(delivery_challan_no__icontains=q)
        )
    return render(
        request,
        "purchasing/grn_list.html",
        {
            "awaiting": awaiting,
            "page": paginate(request, receipts),
            "q": q,
            "can_receive": can(request.user, "purchase.receive"),
        },
    )


@require_permission("purchase.view")
def grn_detail(request, pk):
    receipt = get_object_or_404(GoodsReceipt.objects.select_related("purchase_order__supplier", "received_by"), pk=pk)
    lines = receipt.lines.select_related("po_line__product", "stock_movement")
    return render(
        request,
        "purchasing/grn_detail.html",
        {
            "receipt": receipt,
            "lines": lines,
            "invoice": PurchaseInvoice.objects.filter(goods_receipt=receipt).first(),
            "can_invoice": can(request.user, "purchase.invoice")
            and bool(procurement.invoiceable(GoodsReceipt.objects.filter(pk=receipt.pk))),
        },
    )
