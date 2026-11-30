"""Sales screens. Every view checks its permission on the server; the rules live in services.py."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounting import services as gl
from apps.accounts.models import Role
from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services as svc
from .forms import (
    BookingFilterForm,
    BookingForm,
    DeliveryForm,
    DistributionForm,
    InvoiceFilterForm,
    InvoiceForm,
    OrderFilterForm,
    OrderHeaderForm,
    OrderLineFormSet,
    ReceiptForm,
)
from .models import (
    DELIVERABLE_STATUSES,
    BookingStatus,
    DeliveryOrder,
    DocBooking,
    InvoiceStatus,
    OrderKind,
    SalesInvoice,
    SalesOrder,
    SOStatus,
)

KIND_TITLES = {OrderKind.FEED: "Sales orders — Feed", OrderKind.DOC: "Sales orders — DOC"}


def _history(entity, pk):
    return ActivityLog.objects.filter(entity_type=entity, entity_id=str(pk)).order_by("created_at")


def _run(request, action, success, **kwargs):
    """Call a service; show its rule message on failure. Returns the result or None."""
    try:
        result = action(actor=request.user, request=request, **kwargs)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return None
    messages.success(request, success.format(result=result))
    return result


# --- DOC bookings and distribution -----------------------------------------------------------------------


@require_permission("sales.view")
def booking_list(request):
    form = BookingFilterForm(request.GET or None)
    bookings = DocBooking.objects.select_related("customer", "product")
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            bookings = bookings.filter(
                Q(number__icontains=q) | Q(customer__name__icontains=q) | Q(customer__code__icontains=q)
            )
        if form.cleaned_data["status"]:
            bookings = bookings.filter(status=form.cleaned_data["status"])
    return render(
        request,
        "sales/booking_list.html",
        {
            "page": paginate(request, bookings.order_by("hatch_date", "created_at", "id")),
            "filter_form": form,
            "can_book": can(request.user, "sales.booking"),
            "can_order": can(request.user, "sales.order"),
        },
    )


@require_permission("sales.booking")
def booking_create(request):
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        booking = _run(
            request,
            svc.create_booking,
            "{result} booked.",
            customer=data["customer"],
            product=data["product"],
            hatch_date=data["hatch_date"],
            quantity=data["quantity"],
            advance=data["advance"] or 0,
        )
        if booking:
            return redirect("sales:booking_list")
    return render(request, "sales/booking_form.html", {"form": form})


@require_POST
@require_permission("sales.booking")
def booking_cancel(request, pk):
    _run(request, svc.cancel_booking, "{result} cancelled.", booking=get_object_or_404(DocBooking, pk=pk))
    return redirect("sales:booking_list")


@require_POST
@require_permission("sales.order")
def booking_order(request, pk):
    order = _run(
        request, svc.create_doc_order, "Draft DOC order {result} created.", booking=get_object_or_404(DocBooking, pk=pk)
    )
    return redirect("sales:order_detail", pk=order.pk) if order else redirect("sales:booking_list")


@require_permission("sales.view")
def distribution(request):
    form = DistributionForm(request.POST or None)
    if request.method == "POST":
        if not can(request.user, "sales.distribute"):
            raise PermissionDenied
        if form.is_valid():
            data = form.cleaned_data
            try:
                allocated = svc.distribute_hatch(
                    actor=request.user,
                    product=data["product"],
                    hatch_date=data["hatch_date"],
                    available=data["available"],
                    request=request,
                )
            except BusinessRuleError as exc:
                messages.error(request, str(exc))
            else:
                total = sum(b.allocated_quantity for b in allocated)
                messages.success(
                    request, f"{total:,} chicks allocated to {len(allocated)} booking(s), first come first served."
                )
                return redirect("sales:distribution")
    hatches = (
        DocBooking.objects.filter(status=BookingStatus.BOOKED)
        .values("product__id", "product__sku", "product__name", "hatch_date")
        .annotate(bookings=Count("id"), chicks=Sum("quantity"))
        .order_by("hatch_date", "product__sku")
    )
    confirmed = DocBooking.objects.filter(status=BookingStatus.CONFIRMED).select_related("customer", "product")
    return render(
        request,
        "sales/distribution.html",
        {
            "form": form,
            "hatches": hatches,
            "confirmed": confirmed.order_by("hatch_date", "id")[:50],
            "can_distribute": can(request.user, "sales.distribute"),
            "can_order": can(request.user, "sales.order"),
        },
    )


# --- Sales orders -----------------------------------------------------------------------------------------


def _order_list(request, kind):
    form = OrderFilterForm(request.GET or None)
    orders = (
        SalesOrder.objects.filter(kind=kind)
        .select_related("customer", "created_by")
        .annotate(line_count=Count("lines"))
        .prefetch_related("lines")
    )
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            orders = orders.filter(
                Q(number__icontains=q) | Q(customer__name__icontains=q) | Q(customer__code__icontains=q)
            )
        if form.cleaned_data["status"]:
            orders = orders.filter(status=form.cleaned_data["status"])
    waiting = SalesOrder.objects.filter(kind=kind, status=SOStatus.SUBMITTED).count()
    return render(
        request,
        "sales/order_list.html",
        {
            "kind": kind,
            "title": KIND_TITLES[kind],
            "page": paginate(request, orders.order_by("-order_date", "-id")),
            "filter_form": form,
            "waiting": waiting,
            "can_create": kind == OrderKind.FEED and can(request.user, "sales.order"),
        },
    )


@require_permission("sales.view")
def feed_orders(request):
    return _order_list(request, OrderKind.FEED)


@require_permission("sales.view")
def doc_orders(request):
    return _order_list(request, OrderKind.DOC)


@require_permission("sales.order")
def order_create(request):
    header = OrderHeaderForm(request.POST or None)
    lines = OrderLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        data = header.cleaned_data
        order = _run(
            request,
            svc.create_feed_order,
            "{result} saved as a draft. Prices were taken from the price chart.",
            customer=data["customer"],
            order_date=data["order_date"],
            warehouse=data["warehouse"],
            notes=data["notes"],
            lines=lines.line_data(),
        )
        if order:
            return redirect("sales:order_detail", pk=order.pk)
    return render(request, "sales/order_form.html", {"header": header, "lines": lines})


@require_permission("sales.view")
def order_detail(request, pk):
    order = get_object_or_404(
        SalesOrder.objects.select_related("customer", "warehouse", "booking", "created_by", "decided_by"), pk=pk
    )
    user = request.user
    own = order.created_by_id == user.pk or user.role in (Role.ADMIN, Role.MANAGER)
    deciding = (
        order.status == SOStatus.SUBMITTED
        and can(user, "sales.approve")
        and (order.created_by_id != user.pk or user.is_admin)
    )
    exposure = svc.credit_exposure(order.customer, exclude_order=order) if order.status == SOStatus.SUBMITTED else None
    return render(
        request,
        "sales/order_detail.html",
        {
            "order": order,
            "lines": order.lines.select_related("product"),
            "deliveries": order.deliveries.select_related("invoice").order_by("id"),
            "exposure": exposure,
            "after": exposure + order.total if exposure is not None else None,
            "can_submit": order.status == SOStatus.DRAFT and own and can(user, "sales.order"),
            "can_cancel": order.status in (SOStatus.DRAFT, SOStatus.SUBMITTED, SOStatus.APPROVED, SOStatus.REJECTED)
            and own
            and can(user, "sales.order")
            and not order.deliveries.exists(),
            "can_decide": deciding,
            "own_waiting": order.status == SOStatus.SUBMITTED and order.created_by_id == user.pk and not user.is_admin,
            "can_deliver": order.status in DELIVERABLE_STATUSES and can(user, "sales.deliver"),
            "timeline": _history("SalesOrder", order.pk),
        },
    )


def _order_action(request, pk, action, success, **extra):
    order = get_object_or_404(SalesOrder, pk=pk)
    _run(request, action, success, order=order, **extra)
    return redirect("sales:order_detail", pk=order.pk)


@require_POST
@require_permission("sales.order")
def order_submit(request, pk):
    return _order_action(request, pk, svc.submit_order, "{result} submitted for approval.")


@require_POST
@require_permission("sales.order")
def order_cancel(request, pk):
    return _order_action(request, pk, svc.cancel_order, "{result} cancelled.")


@require_POST
@require_permission("sales.approve")
def order_approve(request, pk):
    return _order_action(request, pk, svc.approve_order, "{result} approved. It can now be delivered.")


@require_POST
@require_permission("sales.approve")
def order_reject(request, pk):
    return _order_action(request, pk, svc.reject_order, "{result} rejected.", reason=request.POST.get("reason", ""))


# --- Delivery orders --------------------------------------------------------------------------------------


@require_permission("sales.view")
def delivery_list(request):
    q = (request.GET.get("q") or "").strip()
    deliveries = DeliveryOrder.objects.select_related("sales_order__customer", "warehouse", "invoice")
    if q:
        deliveries = deliveries.filter(
            Q(number__icontains=q) | Q(sales_order__number__icontains=q) | Q(sales_order__customer__name__icontains=q)
        )
    ready = (
        SalesOrder.objects.filter(status__in=DELIVERABLE_STATUSES)
        .select_related("customer")
        .order_by("order_date", "id")
    )
    return render(
        request,
        "sales/delivery_list.html",
        {
            "page": paginate(request, deliveries.order_by("-delivery_date", "-id")),
            "q": q,
            "ready": ready[:20] if can(request.user, "sales.deliver") else [],
        },
    )


@require_permission("sales.deliver")
def delivery_create(request, order_pk):
    order = get_object_or_404(SalesOrder.objects.select_related("customer", "warehouse"), pk=order_pk)
    if order.status not in DELIVERABLE_STATUSES:
        messages.error(request, f"{order} is {order.get_status_display().lower()}; only approved orders are delivered.")
        return redirect("sales:order_detail", pk=order.pk)
    form = DeliveryForm(request.POST or None, order=order)
    if request.method == "POST" and form.is_valid():
        delivery = _run(
            request,
            svc.create_delivery,
            "{result} dispatched: the goods are out of stock.",
            order=order,
            quantities=form.quantities(),
            delivery_date=form.cleaned_data["delivery_date"],
            **form.transport(),
        )
        if delivery:
            return redirect("sales:delivery_detail", pk=delivery.pk)
    return render(request, "sales/delivery_form.html", {"order": order, "form": form})


@require_permission("sales.view")
def delivery_detail(request, pk):
    delivery = get_object_or_404(
        DeliveryOrder.objects.select_related("sales_order__customer", "warehouse", "created_by"), pk=pk
    )
    invoice = SalesInvoice.objects.filter(delivery=delivery).first()
    return render(
        request,
        "sales/delivery_detail.html",
        {
            "delivery": delivery,
            "lines": delivery.lines.select_related("order_line__product", "stock_movement"),
            "invoice": invoice,
            "can_invoice": invoice is None and can(request.user, "sales.invoice"),
        },
    )


# --- Sales invoices and money receipts -------------------------------------------------------------------


@require_permission("sales.invoice")
def invoice_list(request):
    form = InvoiceFilterForm(request.GET or None)
    invoices = SalesInvoice.objects.select_related("customer", "delivery__sales_order")
    if form.is_valid():
        if q := form.cleaned_data["q"].strip():
            invoices = invoices.filter(
                Q(number__icontains=q) | Q(customer__name__icontains=q) | Q(delivery__number__icontains=q)
            )
        if form.cleaned_data["status"]:
            invoices = invoices.filter(status=form.cleaned_data["status"])
    pending = (
        DeliveryOrder.objects.filter(invoice__isnull=True)
        .select_related("sales_order__customer")
        .order_by("delivery_date", "id")
    )
    due = SalesInvoice.objects.exclude(status=InvoiceStatus.PAID).aggregate(a=Sum("amount"), r=Sum("received_amount"))
    return render(
        request,
        "sales/invoice_list.html",
        {
            "page": paginate(request, invoices.order_by("-invoice_date", "-id")),
            "filter_form": form,
            "pending": pending[:20],
            "pending_count": pending.count(),
            "due": (due["a"] or 0) - (due["r"] or 0),
        },
    )


@require_permission("sales.invoice")
def invoice_create(request, delivery_pk):
    delivery = get_object_or_404(DeliveryOrder.objects.select_related("sales_order__customer"), pk=delivery_pk)
    existing = SalesInvoice.objects.filter(delivery=delivery).first()
    if existing:
        messages.info(request, f"{delivery} is already invoiced.")
        return redirect("sales:invoice_detail", pk=existing.pk)
    form = InvoiceForm(request.POST or None, delivery=delivery)
    if request.method == "POST" and form.is_valid():
        invoice = _run(
            request,
            svc.create_invoice,
            "{result} issued and posted.",
            delivery=delivery,
            invoice_date=form.cleaned_data["invoice_date"],
            due_date=form.cleaned_data["due_date"],
        )
        if invoice:
            return redirect("sales:invoice_detail", pk=invoice.pk)
    return render(
        request,
        "sales/invoice_form.html",
        {"delivery": delivery, "form": form, "lines": delivery.lines.select_related("order_line__product")},
    )


@require_permission("sales.invoice")
def invoice_detail(request, pk):
    gl.ensure_chart()
    invoice = get_object_or_404(
        SalesInvoice.objects.select_related("customer", "delivery__sales_order", "voucher", "created_by"), pk=pk
    )
    can_receive = invoice.status != InvoiceStatus.PAID and can(request.user, "sales.receipt")
    return render(
        request,
        "sales/invoice_detail.html",
        {
            "invoice": invoice,
            "lines": invoice.delivery.lines.select_related("order_line__product"),
            "receipts": invoice.receipts.select_related("bank_account", "voucher"),
            "receipt_form": ReceiptForm(invoice=invoice) if can_receive else None,
        },
    )


@require_POST
@require_permission("sales.receipt")
def receipt_create(request, pk):
    invoice = get_object_or_404(SalesInvoice, pk=pk)
    form = ReceiptForm(request.POST, invoice=invoice)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect("sales:invoice_detail", pk=invoice.pk)
    data = form.cleaned_data
    _run(
        request,
        svc.receive_payment,
        "{result} recorded and posted.",
        invoice=invoice,
        bank_account=data["bank_account"],
        receipt_date=data["receipt_date"],
        amount=data["amount"],
        reference=data["reference"],
    )
    return redirect("sales:invoice_detail", pk=invoice.pk)
