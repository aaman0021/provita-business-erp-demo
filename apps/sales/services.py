"""Sales rules (week 2). Views stay thin; every function checks its permission and locks what it changes.

* Prices: feed orders take the price chart price valid on the order date (else the item's selling
  price); DOC orders take the booking rate. Prices are never typed on an order.
* DOC bookings are allocated first come, first served by the booking distribution; a confirmed booking
  becomes one DOC sales order.
* An order is approved by a Manager / Administrator who did not create it (Administrators exempt, D6),
  and only if the customer's credit exposure stays within the credit limit.
* A delivery order takes the goods out of stock (issue, reason Dispatch → Cost of goods sold, D16).
* A sales invoice belongs to one delivery order, at the delivered quantities × the order prices, and posts
  Dr Accounts receivable / Cr Sales. Money receipts post Dr bank / Cr Accounts receivable.
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, VoucherSource
from apps.accounts.models import Role
from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.catalog.models import MAX_QUANTITY
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number
from apps.inventory.models import MovementType, Reason
from apps.inventory.services import apply_movement, default_warehouse

from .models import (
    DELIVERABLE_STATUSES,
    OPEN_ORDER_STATUSES,
    BookingStatus,
    DeliveryLine,
    DeliveryOrder,
    DeliveryStatus,
    DocBooking,
    InvoiceStatus,
    MoneyReceipt,
    OrderKind,
    SalesInvoice,
    SalesOrder,
    SalesOrderLine,
    SalesPrice,
    SOStatus,
    is_doc,
)

CENT = Decimal("0.01")
SALES_ACCOUNT = {OrderKind.FEED: gl.SALES_FEED, OrderKind.DOC: gl.SALES_DOC}


def _lock(model, obj):
    return model.objects.select_for_update().get(pk=obj.pk)


def _check_customer(customer):
    if not customer.is_active:
        raise BusinessRuleError(f"{customer} is inactive.")


# --- Prices ---------------------------------------------------------------------------------------------


def current_price(product, on=None) -> Decimal:
    """The price chart price valid on `on` (latest effective date on or before it), else the selling price."""
    on = on or timezone.localdate()
    row = (
        SalesPrice.objects.filter(product=product, is_active=True, effective_from__lte=on)
        .order_by("-effective_from")
        .first()
    )
    return row.price if row else product.selling_price


# --- Credit limit -----------------------------------------------------------------------------------------


def credit_exposure(customer, exclude_order=None) -> Decimal:
    """Unpaid invoice balances + the not-yet-invoiced value of the customer's open orders."""
    invoices = SalesInvoice.objects.filter(customer=customer).aggregate(a=Sum("amount"), r=Sum("received_amount"))
    unpaid = (invoices["a"] or Decimal("0")) - (invoices["r"] or Decimal("0"))
    open_orders = SalesOrder.objects.filter(customer=customer, status__in=OPEN_ORDER_STATUSES)
    if exclude_order is not None:
        open_orders = open_orders.exclude(pk=exclude_order.pk)
    uninvoiced = Decimal("0")
    for order in open_orders.prefetch_related("lines"):
        invoiced = SalesInvoice.objects.filter(delivery__sales_order=order).aggregate(a=Sum("amount"))["a"]
        uninvoiced += order.total - (invoiced or Decimal("0"))
    return unpaid + uninvoiced


# --- DOC bookings -----------------------------------------------------------------------------------------


@transaction.atomic
def create_booking(*, actor, customer, product, hatch_date, quantity, advance=Decimal("0"), request=None) -> DocBooking:
    ensure_can(actor, "sales.booking")
    _check_customer(customer)
    if not is_doc(product) or not product.is_active:
        raise BusinessRuleError(f"{product.sku} is not an active day-old chick item.")
    if hatch_date < timezone.localdate():
        raise BusinessRuleError("The hatch date cannot be in the past.")
    if not 1 <= quantity <= MAX_QUANTITY:
        raise BusinessRuleError(f"Quantity must be from 1 to {MAX_QUANTITY:,}.")
    rate = current_price(product, hatch_date)
    advance = Decimal(advance or 0).quantize(CENT)
    if advance < 0 or advance > rate * quantity:
        raise BusinessRuleError("The advance must be between 0 and the booking value.")
    booking = DocBooking.objects.create(
        customer=customer,
        product=product,
        hatch_date=hatch_date,
        quantity=quantity,
        rate=rate,
        advance=advance,
        created_by=actor,
    )
    assign_number(booking, "number", "BK")
    log_activity(actor=actor, action=Action.CREATE, entity=booking, request=request)
    return booking


@transaction.atomic
def cancel_booking(*, actor, booking, request=None) -> DocBooking:
    ensure_can(actor, "sales.booking")
    booking = _lock(DocBooking, booking)
    if booking.status not in (BookingStatus.BOOKED, BookingStatus.CONFIRMED):
        raise BusinessRuleError(f"{booking} is {booking.get_status_display().lower()} and cannot be cancelled.")
    old = booking.status
    booking.status = BookingStatus.CANCELLED
    booking.save(update_fields=["status"])
    log_activity(
        actor=actor, action=Action.UPDATE, entity=booking, changes={"status": [old, booking.status]}, request=request
    )
    return booking


@transaction.atomic
def distribute_hatch(*, actor, product, hatch_date, available: int, request=None) -> list[DocBooking]:
    """Allocate the chicks of one hatch to its open bookings, first come, first served.
    Returns the bookings that received chicks."""
    ensure_can(actor, "sales.distribute")
    if not 1 <= available <= MAX_QUANTITY:
        raise BusinessRuleError(f"Available chicks must be from 1 to {MAX_QUANTITY:,}.")
    bookings = list(
        DocBooking.objects.select_for_update()
        .filter(product=product, hatch_date=hatch_date, status=BookingStatus.BOOKED)
        .order_by("created_at", "id")
    )
    if not bookings:
        raise BusinessRuleError("There are no open bookings for this item and hatch date.")
    left, allocated = available, []
    for booking in bookings:
        if left == 0:
            break
        give = min(left, booking.quantity)
        booking.allocated_quantity, booking.status = give, BookingStatus.CONFIRMED
        booking.save(update_fields=["allocated_quantity", "status"])
        left -= give
        allocated.append(booking)
        log_activity(
            actor=actor,
            action=Action.UPDATE,
            entity=booking,
            changes={"allocated": ["0", f"{give} of {booking.quantity}"]},
            request=request,
        )
    return allocated


# --- Sales orders -----------------------------------------------------------------------------------------


def _new_order(actor, *, kind, customer, order_date, warehouse, notes, booking=None):
    _check_customer(customer)
    warehouse = warehouse or default_warehouse()
    if not warehouse.is_active:
        raise BusinessRuleError(f"{warehouse} is inactive.")
    order = SalesOrder.objects.create(
        kind=kind,
        customer=customer,
        order_date=order_date,
        warehouse=warehouse,
        notes=(notes or "").strip(),
        booking=booking,
        created_by=actor,
    )
    assign_number(order, "number", "SO")
    return order


@transaction.atomic
def create_feed_order(*, actor, customer, order_date, lines, warehouse=None, notes="", request=None) -> SalesOrder:
    """`lines`: [{"product": Product, "quantity": int}]. Prices come from the price chart."""
    ensure_can(actor, "sales.order")
    if not lines:
        raise BusinessRuleError("Add at least one item.")
    seen = set()
    for line in lines:
        product = line["product"]
        if product.pk in seen:
            raise BusinessRuleError(f"{product.sku} appears more than once.")
        seen.add(product.pk)
        if not product.is_active:
            raise BusinessRuleError(f"{product.sku} is inactive.")
        if is_doc(product):
            raise BusinessRuleError(f"{product.sku} is a day-old chick item: sell it through a DOC booking.")
        if not 1 <= line["quantity"] <= MAX_QUANTITY:
            raise BusinessRuleError(f"{product.sku}: quantity must be from 1 to {MAX_QUANTITY:,}.")
    order = _new_order(
        actor, kind=OrderKind.FEED, customer=customer, order_date=order_date, warehouse=warehouse, notes=notes
    )
    for line in lines:
        price = current_price(line["product"], order_date)
        if not price or price <= 0:
            raise BusinessRuleError(f"{line['product'].sku} has no sales price. Add it to the price chart first.")
        SalesOrderLine.objects.create(order=order, product=line["product"], quantity=line["quantity"], unit_price=price)
    log_activity(actor=actor, action=Action.CREATE, entity=order, request=request)
    return order


@transaction.atomic
def create_doc_order(*, actor, booking, order_date=None, warehouse=None, request=None) -> SalesOrder:
    """One DOC order from a confirmed booking: the allocated chicks at the booking rate."""
    ensure_can(actor, "sales.order")
    booking = _lock(DocBooking, booking)
    if booking.status != BookingStatus.CONFIRMED:
        raise BusinessRuleError(f"{booking} has no confirmed chicks yet (run the booking distribution).")
    order = _new_order(
        actor,
        kind=OrderKind.DOC,
        customer=booking.customer,
        order_date=order_date or timezone.localdate(),
        warehouse=warehouse,
        notes=f"Booking {booking.number}, hatch {booking.hatch_date:%d %b %Y}",
        booking=booking,
    )
    SalesOrderLine.objects.create(
        order=order, product=booking.product, quantity=booking.allocated_quantity, unit_price=booking.rate
    )
    booking.status = BookingStatus.ORDERED
    booking.save(update_fields=["status"])
    log_activity(actor=actor, action=Action.CREATE, entity=order, request=request)
    return order


def _order_step(actor, order, *, frm, to, permission, owner_only=False, not_own=False, note="", request=None):
    ensure_can(actor, permission)
    order = _lock(SalesOrder, order)
    if order.status not in frm:
        raise BusinessRuleError(f"{order} is {order.get_status_display().lower()}; this is not possible now.")
    if owner_only and order.created_by_id != actor.pk and actor.role not in (Role.ADMIN, Role.MANAGER):
        raise BusinessRuleError("Only the person who created the order can do this.")
    if not_own and order.created_by_id == actor.pk and not actor.is_admin:
        raise BusinessRuleError("You cannot approve or reject your own order.")
    old = order.status
    order.status = to
    if not_own:
        order.decided_by, order.decided_at, order.decision_note = actor, timezone.now(), note[:500]
    order.save()
    changes = {"status": [old, to]}
    if note:
        changes["note"] = ["", note]
    log_activity(actor=actor, action=Action.UPDATE, entity=order, changes=changes, request=request)
    return order


@transaction.atomic
def submit_order(*, actor, order, request=None):
    return _order_step(
        actor,
        order,
        frm=[SOStatus.DRAFT],
        to=SOStatus.SUBMITTED,
        permission="sales.order",
        owner_only=True,
        request=request,
    )


@transaction.atomic
def approve_order(*, actor, order, request=None):
    """Approve within the credit limit: unpaid invoices + other open orders + this order ≤ limit."""
    ensure_can(actor, "sales.approve")
    locked = _lock(SalesOrder, order)
    customer = type(locked.customer).objects.select_for_update().get(pk=locked.customer_id)
    exposure = credit_exposure(customer, exclude_order=locked) + locked.total
    if exposure > customer.credit_limit:
        raise BusinessRuleError(
            f"Credit limit exceeded: {customer.name} would owe {exposure:,.2f} against a limit of "
            f"{customer.credit_limit:,.2f}. Collect payment or raise the limit first."
        )
    return _order_step(
        actor,
        locked,
        frm=[SOStatus.SUBMITTED],
        to=SOStatus.APPROVED,
        permission="sales.approve",
        not_own=True,
        request=request,
    )


@transaction.atomic
def reject_order(*, actor, order, reason, request=None):
    if not (reason or "").strip():
        raise BusinessRuleError("Please give a reason for rejecting.")
    order = _order_step(
        actor,
        order,
        frm=[SOStatus.SUBMITTED],
        to=SOStatus.REJECTED,
        permission="sales.approve",
        not_own=True,
        note=reason.strip(),
        request=request,
    )
    if order.booking_id:  # the chicks go back to the booking
        DocBooking.objects.filter(pk=order.booking_id).update(status=BookingStatus.CONFIRMED)
    return order


@transaction.atomic
def cancel_order(*, actor, order, request=None):
    order = _lock(SalesOrder, order)
    if order.deliveries.exists():
        raise BusinessRuleError(f"{order} has deliveries and cannot be cancelled.")
    order = _order_step(
        actor,
        order,
        frm=[SOStatus.DRAFT, SOStatus.SUBMITTED, SOStatus.APPROVED, SOStatus.REJECTED],
        to=SOStatus.CANCELLED,
        permission="sales.order",
        owner_only=True,
        request=request,
    )
    if order.booking_id:
        DocBooking.objects.filter(pk=order.booking_id).update(status=BookingStatus.CONFIRMED)
    return order


# --- Delivery orders --------------------------------------------------------------------------------------


@transaction.atomic
def create_delivery(
    *, actor, order, quantities: dict[int, int], delivery_date, request=None, **transport
) -> DeliveryOrder:
    """Dispatch goods for an approved order — all lines or none. `quantities`: order line id -> quantity."""
    ensure_can(actor, "sales.deliver")
    order = _lock(SalesOrder, order)
    if order.status not in DELIVERABLE_STATUSES:
        raise BusinessRuleError(f"{order} is {order.get_status_display().lower()}; only approved orders are delivered.")
    lines = {
        line.pk: line
        for line in SalesOrderLine.objects.select_for_update().filter(order=order).select_related("product")
    }
    if set(quantities) - set(lines):
        raise BusinessRuleError("Some lines do not belong to this order.")
    to_send = {}
    for line_id, qty in quantities.items():
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0:
            raise BusinessRuleError("Quantities must be whole numbers of 0 or more.")
        if qty == 0:
            continue
        line = lines[line_id]
        if qty > line.outstanding:
            raise BusinessRuleError(
                f"{line.product.sku}: {qty} requested but only {line.outstanding} still to deliver."
            )
        to_send[line_id] = qty
    if not to_send:
        raise BusinessRuleError("Enter a quantity for at least one line.")
    allowed = {"vehicle_no", "driver_name", "driver_phone", "remarks"}
    delivery = DeliveryOrder.objects.create(
        sales_order=order,
        warehouse=order.warehouse,
        delivery_date=delivery_date,
        created_by=actor,
        **{k: (v or "").strip() for k, v in transport.items() if k in allowed},
    )
    assign_number(delivery, "number", "DO")
    for line_id, qty in to_send.items():
        line = lines[line_id]
        movement = apply_movement(
            actor=actor,
            product_id=line.product_id,
            movement_type=MovementType.ISSUE,
            quantity=qty,
            reason=Reason.DISPATCH,
            note=f"{delivery.number} / {order.number} to {order.customer.name}",
            warehouse=order.warehouse,
        )
        DeliveryLine.objects.create(delivery=delivery, order_line=line, quantity=qty, stock_movement=movement)
        line.quantity_delivered += qty
        line.save(update_fields=["quantity_delivered"])
    order.status = (
        SOStatus.DELIVERED if all(x.outstanding == 0 for x in lines.values()) else SOStatus.PARTIALLY_DELIVERED
    )
    order.save(update_fields=["status"])
    log_activity(
        actor=actor,
        action=Action.CREATE,
        entity=delivery,
        changes={"units": ["", str(sum(to_send.values()))], "order": ["", order.number]},
        request=request,
    )
    return delivery


# --- Sales invoices and money receipts -------------------------------------------------------------------


@transaction.atomic
def create_invoice(*, actor, delivery, invoice_date, due_date, request=None) -> SalesInvoice:
    ensure_can(actor, "sales.invoice")
    delivery = DeliveryOrder.objects.select_for_update().select_related("sales_order__customer").get(pk=delivery.pk)
    if SalesInvoice.objects.filter(delivery=delivery).exists():
        raise BusinessRuleError(f"{delivery} is already invoiced.")
    if due_date < invoice_date:
        raise BusinessRuleError("The due date cannot be before the invoice date.")
    if invoice_date < delivery.delivery_date:
        raise BusinessRuleError("The invoice date cannot be before the delivery date.")
    order = delivery.sales_order
    amount = delivery.amount
    invoice = SalesInvoice.objects.create(
        customer=order.customer,
        delivery=delivery,
        invoice_date=invoice_date,
        due_date=due_date,
        amount=amount,
        created_by=actor,
    )
    assign_number(invoice, "number", "INV")
    text = f"{invoice.number} {order.customer.name} for {delivery.number} / {order.number}"
    invoice.voucher = gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.SALES_INVOICE,
        source_ref=invoice.number,
        narration=text,
        voucher_date=invoice_date,
        lines=[(gl.RECEIVABLE, amount, 0, text), (SALES_ACCOUNT[order.kind], 0, amount, text)],
    )
    invoice.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=invoice, changes={"amount": ["", f"{amount:,.2f}"]}, request=request
    )
    return invoice


@transaction.atomic
def receive_payment(
    *, actor, invoice, bank_account: Account, receipt_date, amount, reference="", request=None
) -> MoneyReceipt:
    ensure_can(actor, "sales.receipt")
    if not (bank_account.is_bank and bank_account.is_active):
        raise BusinessRuleError("Receive into an active bank or cash account.")
    invoice = _lock(SalesInvoice, invoice)
    amount = Decimal(amount or 0).quantize(CENT)
    if amount <= 0:
        raise BusinessRuleError("The amount must be more than zero.")
    if amount > invoice.outstanding:
        raise BusinessRuleError(f"{amount:,.2f} is more than the {invoice.outstanding:,.2f} still due on {invoice}.")
    if receipt_date < invoice.invoice_date:
        raise BusinessRuleError("The receipt date cannot be before the invoice date.")
    receipt = MoneyReceipt.objects.create(
        invoice=invoice,
        receipt_date=receipt_date,
        bank_account=bank_account,
        reference=(reference or "").strip(),
        amount=amount,
        created_by=actor,
    )
    assign_number(receipt, "number", "MR")
    invoice.received_amount += amount
    invoice.status = InvoiceStatus.PAID if invoice.received_amount == invoice.amount else InvoiceStatus.PARTIALLY_PAID
    invoice.save(update_fields=["received_amount", "status"])
    customer = invoice.customer
    text = f"{receipt.number} from {customer.name} for {invoice.number}" + (
        f" ref. {receipt.reference}" if receipt.reference else ""
    )
    receipt.voucher = gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.MONEY_RECEIPT,
        source_ref=receipt.number,
        narration=text,
        voucher_date=receipt_date,
        lines=[(bank_account.code, amount, 0, text), (gl.RECEIVABLE, 0, amount, text)],
    )
    receipt.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=receipt, changes={"amount": ["", f"{amount:,.2f}"]}, request=request
    )
    return receipt


# --- Confirmation from Distribution (week 3) -------------------------------------------------------------


@transaction.atomic
def confirm_delivered(*, actor, delivery, request=None) -> DeliveryOrder:
    """The customer received the goods (confirmed when a distribution trip is completed)."""
    ensure_can(actor, "distribution.manage")
    delivery = _lock(DeliveryOrder, delivery)
    if delivery.status == DeliveryStatus.DELIVERED:
        return delivery
    delivery.status = DeliveryStatus.DELIVERED
    delivery.save(update_fields=["status"])
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=delivery,
        changes={"status": ["DISPATCHED", "DELIVERED"]},
        request=request,
    )
    return delivery
