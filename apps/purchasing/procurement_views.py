"""Screens for requisitions, comparative statements, purchase invoices and supplier payments.
Every view checks its permission on the server; the rules are in procurement.py."""

from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounting import services as gl
from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate
from apps.suppliers.models import Supplier

from . import procurement as svc
from .models import (
    ComparativeStatement,
    CSStatus,
    GoodsReceipt,
    InvoiceStatus,
    PRStatus,
    PurchaseInvoice,
    PurchaseRequisition,
    SupplierPayment,
)
from .procurement_forms import (
    CSFilterForm,
    InvoiceFilterForm,
    InvoiceForm,
    PaymentForm,
    PRFilterForm,
    PRForm,
    PRLineFormSet,
    QuotationForm,
)


def _history(model_name, pk):
    return ActivityLog.objects.filter(entity_type=model_name, entity_id=str(pk)).order_by("created_at")


# --- Purchase requisitions ------------------------------------------------------------------------------


@require_permission("purchase.requisition")
def pr_list(request):
    form = PRFilterForm(request.GET or None)
    prs = PurchaseRequisition.objects.select_related("created_by").annotate(line_count=Count("lines"))
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            prs = prs.filter(Q(number__icontains=q) | Q(department__icontains=q) | Q(purpose__icontains=q))
        if form.cleaned_data["status"]:
            prs = prs.filter(status=form.cleaned_data["status"])
    waiting = PurchaseRequisition.objects.filter(status=PRStatus.SUBMITTED).count()
    return render(
        request,
        "purchasing/pr_list.html",
        {"page": paginate(request, prs.order_by("-created_at", "-id")), "filter_form": form, "waiting": waiting},
    )


@require_permission("purchase.requisition")
def pr_create(request):
    header = PRForm(request.POST or None)
    lines = PRLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        try:
            pr = svc.create_requisition(
                actor=request.user, lines=lines.line_data(), request=request, **header.cleaned_data
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{pr} saved as a draft. Submit it when it is complete.")
            return redirect("purchasing:pr_detail", pk=pr.pk)
    return render(request, "purchasing/pr_form.html", {"header": header, "lines": lines})


@require_permission("purchase.requisition")
def pr_detail(request, pk):
    pr = get_object_or_404(PurchaseRequisition.objects.select_related("created_by", "decided_by"), pk=pk)
    user = request.user
    own = pr.created_by_id == user.pk or user.is_admin
    deciding = (
        pr.status == PRStatus.SUBMITTED
        and can(user, "purchase.approve")
        and (pr.created_by_id != user.pk or user.is_admin)
    )
    return render(
        request,
        "purchasing/pr_detail.html",
        {
            "pr": pr,
            "lines": pr.lines.select_related("product"),
            "statement": ComparativeStatement.objects.filter(requisition=pr).first(),
            "can_submit": pr.status == PRStatus.DRAFT and own,
            "can_cancel": pr.status in (PRStatus.DRAFT, PRStatus.SUBMITTED, PRStatus.REJECTED) and own,
            "can_decide": deciding,
            "own_waiting": pr.status == PRStatus.SUBMITTED and pr.created_by_id == user.pk and not user.is_admin,
            "can_compare": pr.status == PRStatus.APPROVED
            and can(user, "purchase.create")
            and not hasattr(pr, "statement"),
            "timeline": _history("PurchaseRequisition", pr.pk),
        },
    )


def _pr_action(request, pk, action, success, **extra):
    pr = get_object_or_404(PurchaseRequisition, pk=pk)
    try:
        action(actor=request.user, pr=pr, request=request, **extra)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, success.format(pr=pr))
    return redirect("purchasing:pr_detail", pk=pr.pk)


@require_POST
@require_permission("purchase.requisition")
def pr_submit(request, pk):
    return _pr_action(request, pk, svc.submit_requisition, "{pr} submitted for approval.")


@require_POST
@require_permission("purchase.requisition")
def pr_cancel(request, pk):
    return _pr_action(request, pk, svc.cancel_requisition, "{pr} cancelled.")


@require_POST
@require_permission("purchase.approve")
def pr_approve(request, pk):
    return _pr_action(request, pk, svc.approve_requisition, "{pr} approved. Prepare a comparative statement next.")


@require_POST
@require_permission("purchase.approve")
def pr_reject(request, pk):
    return _pr_action(request, pk, svc.reject_requisition, "{pr} rejected.", reason=request.POST.get("reason", ""))


# --- Comparative statements -----------------------------------------------------------------------------


@require_permission("purchase.view")
def cs_list(request):
    form = CSFilterForm(request.GET or None)
    statements = ComparativeStatement.objects.select_related(
        "requisition", "chosen__supplier", "purchase_order"
    ).annotate(quote_count=Count("quotations"))
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            statements = statements.filter(
                Q(number__icontains=q) | Q(requisition__number__icontains=q) | Q(requisition__purpose__icontains=q)
            )
        if form.cleaned_data["status"]:
            statements = statements.filter(status=form.cleaned_data["status"])
    ready = PurchaseRequisition.objects.filter(status=PRStatus.APPROVED, statement__isnull=True).order_by("id")
    return render(
        request,
        "purchasing/cs_list.html",
        {
            "page": paginate(request, statements.order_by("-created_at", "-id")),
            "filter_form": form,
            "ready": ready if can(request.user, "purchase.create") else [],
        },
    )


@require_POST
@require_permission("purchase.create")
def cs_create(request, pr_pk):
    pr = get_object_or_404(PurchaseRequisition, pk=pr_pk)
    try:
        cs = svc.create_statement(actor=request.user, pr=pr, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("purchasing:pr_detail", pk=pr.pk)
    messages.success(request, f"{cs} opened. Add the supplier quotations.")
    return redirect("purchasing:cs_detail", pk=cs.pk)


@require_permission("purchase.view")
def cs_detail(request, pk):
    cs = get_object_or_404(
        ComparativeStatement.objects.select_related(
            "requisition", "chosen", "purchase_order", "created_by", "decided_by"
        ),
        pk=pk,
    )
    pr_lines = list(cs.requisition.lines.select_related("product"))
    quotations = list(cs.quotations.select_related("supplier").prefetch_related("lines"))
    cheapest = min(quotations, key=lambda q: q.total) if quotations else None
    rows = []
    for line in pr_lines:
        prices = []
        for quotation in quotations:
            price = next((ql.unit_price for ql in quotation.lines.all() if ql.pr_line_id == line.pk), None)
            prices.append(price)
        best = min((p for p in prices if p is not None), default=None)
        rows.append(
            {
                "line": line,
                "cells": [
                    (p, p is not None and p == best, p * line.quantity if p is not None else None) for p in prices
                ],
            }
        )
    is_open = cs.status == CSStatus.OPEN
    user = request.user
    return render(
        request,
        "purchasing/cs_detail.html",
        {
            "cs": cs,
            "rows": rows,
            "quotations": quotations,
            "cheapest": cheapest,
            "can_quote": is_open and can(user, "purchase.create"),
            "can_choose": is_open
            and quotations
            and can(user, "purchase.approve")
            and (cs.created_by_id != user.pk or user.is_admin),
            "own_statement": is_open and cs.created_by_id == user.pk and not user.is_admin,
            "timeline": _history("ComparativeStatement", cs.pk),
        },
    )


@require_permission("purchase.create")
def cs_quote(request, pk):
    cs = get_object_or_404(ComparativeStatement.objects.select_related("requisition"), pk=pk)
    if cs.status != CSStatus.OPEN:
        messages.error(request, f"{cs} is decided; no more quotations can be added.")
        return redirect("purchasing:cs_detail", pk=cs.pk)
    form = QuotationForm(request.POST or None, statement=cs)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            svc.add_quotation(
                actor=request.user,
                cs=cs,
                supplier=data["supplier"],
                prices=form.prices(),
                reference=data["reference"],
                delivery_days=data["delivery_days"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Quotation of {data['supplier']} added to {cs}.")
            return redirect("purchasing:cs_detail", pk=cs.pk)
    return render(request, "purchasing/cs_quote_form.html", {"cs": cs, "form": form})


@require_POST
@require_permission("purchase.approve")
def cs_choose(request, pk):
    cs = get_object_or_404(ComparativeStatement, pk=pk)
    quotation = cs.quotations.filter(pk=request.POST.get("quotation") or 0).first()
    if quotation is None:
        messages.error(request, "Choose one of the quotations.")
        return redirect("purchasing:cs_detail", pk=cs.pk)
    try:
        order = svc.choose_quotation(
            actor=request.user,
            cs=cs,
            quotation=quotation,
            justification=request.POST.get("justification", ""),
            request=request,
        )
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("purchasing:cs_detail", pk=cs.pk)
    messages.success(
        request,
        f"{quotation.supplier} chosen. Draft purchase order {order.po_number} created — submit it for approval.",
    )
    return redirect("purchasing:po_detail", pk=order.pk)


# --- Purchase invoices ------------------------------------------------------------------------------------


@require_permission("purchase.invoice")
def pi_list(request):
    form = InvoiceFilterForm(request.GET or None)
    invoices = PurchaseInvoice.objects.select_related("supplier", "goods_receipt")
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            invoices = invoices.filter(
                Q(number__icontains=q)
                | Q(supplier_invoice_no__icontains=q)
                | Q(supplier__name__icontains=q)
                | Q(goods_receipt__grn_number__icontains=q)
            )
        if form.cleaned_data["status"]:
            invoices = invoices.filter(status=form.cleaned_data["status"])
    pending = svc.invoiceable(
        GoodsReceipt.objects.select_related("purchase_order__supplier").order_by("received_date", "id")
    )
    owed = PurchaseInvoice.objects.exclude(status=InvoiceStatus.PAID).aggregate(a=Sum("amount"), p=Sum("paid_amount"))
    return render(
        request,
        "purchasing/pi_list.html",
        {
            "page": paginate(request, invoices.order_by("-invoice_date", "-id")),
            "filter_form": form,
            "pending": pending[:20],
            "pending_count": len(pending),
            "owed": (owed["a"] or 0) - (owed["p"] or 0),
        },
    )


@require_permission("purchase.invoice")
def pi_create(request, grn_pk):
    receipt = get_object_or_404(GoodsReceipt.objects.select_related("purchase_order__supplier"), pk=grn_pk)
    if hasattr(receipt, "invoice"):
        messages.info(request, f"{receipt} is already invoiced.")
        return redirect("purchasing:pi_detail", pk=receipt.invoice.pk)
    expected = svc.receipt_value(receipt)
    form = InvoiceForm(request.POST or None, receipt=receipt, initial={"amount": expected})
    if request.method == "POST" and form.is_valid():
        try:
            invoice = svc.create_invoice(actor=request.user, receipt=receipt, request=request, **form.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{invoice} recorded and posted ({invoice.voucher}).")
            return redirect("purchasing:pi_detail", pk=invoice.pk)
    lines = receipt.lines.select_related("po_line__product")
    return render(
        request, "purchasing/pi_form.html", {"receipt": receipt, "form": form, "lines": lines, "expected": expected}
    )


@require_permission("purchase.invoice")
def pi_detail(request, pk):
    invoice = get_object_or_404(
        PurchaseInvoice.objects.select_related("supplier", "goods_receipt__purchase_order", "voucher", "created_by"),
        pk=pk,
    )
    return render(
        request,
        "purchasing/pi_detail.html",
        {
            "invoice": invoice,
            "lines": invoice.goods_receipt.lines.select_related("po_line__product"),
            "allocations": invoice.allocations.select_related("payment"),
            "can_pay": invoice.status != InvoiceStatus.PAID and can(request.user, "supplier.payment"),
        },
    )


# --- Supplier payments ------------------------------------------------------------------------------------


@require_permission("supplier.payment")
def sp_list(request):
    q = (request.GET.get("q") or "").strip()
    payments = SupplierPayment.objects.select_related("supplier", "bank_account", "voucher")
    if q:
        payments = payments.filter(Q(number__icontains=q) | Q(supplier__name__icontains=q) | Q(reference__icontains=q))
    owing = (
        Supplier.objects.filter(purchase_invoices__status__in=[InvoiceStatus.UNPAID, InvoiceStatus.PARTIALLY_PAID])
        .annotate(
            owed=Sum("purchase_invoices__amount") - Sum("purchase_invoices__paid_amount"),
            open_count=Count("purchase_invoices"),
        )
        .order_by("name")
    )
    return render(
        request,
        "purchasing/sp_list.html",
        {"page": paginate(request, payments.order_by("-payment_date", "-id")), "q": q, "owing": owing},
    )


@require_permission("supplier.payment")
def sp_create(request, supplier_pk):
    gl.ensure_chart()
    supplier = get_object_or_404(Supplier, pk=supplier_pk)
    invoices = PurchaseInvoice.objects.filter(
        supplier=supplier, status__in=[InvoiceStatus.UNPAID, InvoiceStatus.PARTIALLY_PAID]
    ).order_by("due_date", "id")
    if not invoices.exists():
        messages.info(request, f"{supplier} has no open invoices.")
        return redirect("purchasing:sp_list")
    form = PaymentForm(request.POST or None, invoices=invoices)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            payment = svc.pay_supplier(
                actor=request.user,
                supplier=supplier,
                bank_account=data["bank_account"],
                payment_date=data["payment_date"],
                allocations=form.allocations(),
                reference=data["reference"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{payment} recorded and posted ({payment.voucher}).")
            return redirect("purchasing:sp_detail", pk=payment.pk)
    return render(request, "purchasing/sp_form.html", {"supplier": supplier, "form": form})


@require_permission("supplier.payment")
def sp_detail(request, pk):
    payment = get_object_or_404(
        SupplierPayment.objects.select_related("supplier", "bank_account", "voucher", "created_by"), pk=pk
    )
    return render(
        request,
        "purchasing/sp_detail.html",
        {"payment": payment, "allocations": payment.allocations.select_related("invoice__goods_receipt")},
    )
