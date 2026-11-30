"""Week 2 procurement services: purchase requisitions, comparative statements, purchase invoices and
supplier payments. Rules live here; views stay thin.

* A requisition is approved by a Manager / Administrator who did not raise it (Administrators exempt, D6).
* A comparative statement compares supplier quotations for an approved requisition; choosing anything
  but the cheapest complete quotation needs a written justification. Choosing creates the purchase order
  (draft) and marks the requisition Ordered.
* A purchase invoice belongs to one goods receipt and is valued at the received quantities × the order
  price (three-way match). It posts Dr Goods received not invoiced / Cr Accounts payable.
* A supplier payment is allocated to that supplier's open invoices — never more than is outstanding —
  and posts Dr Accounts payable / Cr the bank or cash account.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, Voucher, VoucherSource
from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.catalog.models import MAX_QUANTITY
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number

from . import services as po_services
from .models import (
    ComparativeStatement,
    CSStatus,
    GoodsReceipt,
    InvoiceStatus,
    PaymentAllocation,
    PRLine,
    PRStatus,
    PurchaseInvoice,
    PurchaseRequisition,
    Quotation,
    QuotationLine,
    SupplierPayment,
)

CENT = Decimal("0.01")


def _lock(model, obj):
    return model.objects.select_for_update().get(pk=obj.pk)


# --- Purchase requisitions -----------------------------------------------------------------------------


@transaction.atomic
def create_requisition(*, actor, department, purpose, lines, needed_by=None, request=None) -> PurchaseRequisition:
    ensure_can(actor, "purchase.requisition")
    if not lines:
        raise BusinessRuleError("Add at least one item.")
    seen = set()
    for line in lines:
        if line["product"].pk in seen:
            raise BusinessRuleError(f"{line['product'].sku} appears more than once.")
        seen.add(line["product"].pk)
        if not line["product"].is_active:
            raise BusinessRuleError(f"{line['product'].sku} is inactive.")
        if not 1 <= line["quantity"] <= MAX_QUANTITY:
            raise BusinessRuleError(f"{line['product'].sku}: quantity must be from 1 to {MAX_QUANTITY:,}.")
    pr = PurchaseRequisition.objects.create(
        department=department.strip(), purpose=purpose.strip(), needed_by=needed_by, created_by=actor
    )
    assign_number(pr, "number", "PR")
    for line in lines:
        PRLine.objects.create(requisition=pr, product=line["product"], quantity=line["quantity"])
    log_activity(actor=actor, action=Action.CREATE, entity=pr, request=request)
    return pr


@transaction.atomic
def _transition(actor, pr, *, frm, to, permission, note="", own_rule=None, request=None):
    ensure_can(actor, permission)
    pr = _lock(PurchaseRequisition, pr)
    if pr.status not in frm:
        raise BusinessRuleError(f"{pr} is {pr.get_status_display().lower()}; this is not possible now.")
    if own_rule == "owner_only" and pr.created_by_id != actor.pk and not actor.is_admin:
        raise BusinessRuleError("Only the person who raised the requisition can do this.")
    if own_rule == "not_own" and pr.created_by_id == actor.pk and not actor.is_admin:
        raise BusinessRuleError("You cannot approve or reject your own requisition.")
    old = pr.status
    pr.status = to
    if own_rule == "not_own":
        pr.decided_by, pr.decided_at, pr.decision_note = actor, timezone.now(), note[:500]
    pr.save()
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=pr,
        changes={"status": [old, to], **({"note": ["", note]} if note else {})},
        request=request,
    )
    return pr


def submit_requisition(*, actor, pr, request=None):
    return _transition(
        actor,
        pr,
        frm=[PRStatus.DRAFT],
        to=PRStatus.SUBMITTED,
        permission="purchase.requisition",
        own_rule="owner_only",
        request=request,
    )


def approve_requisition(*, actor, pr, request=None):
    return _transition(
        actor,
        pr,
        frm=[PRStatus.SUBMITTED],
        to=PRStatus.APPROVED,
        permission="purchase.approve",
        own_rule="not_own",
        request=request,
    )


def reject_requisition(*, actor, pr, reason, request=None):
    if not (reason or "").strip():
        raise BusinessRuleError("Please give a reason for rejecting.")
    return _transition(
        actor,
        pr,
        frm=[PRStatus.SUBMITTED],
        to=PRStatus.REJECTED,
        permission="purchase.approve",
        own_rule="not_own",
        note=reason.strip(),
        request=request,
    )


def cancel_requisition(*, actor, pr, request=None):
    return _transition(
        actor,
        pr,
        frm=[PRStatus.DRAFT, PRStatus.SUBMITTED, PRStatus.REJECTED],
        to=PRStatus.CANCELLED,
        permission="purchase.requisition",
        own_rule="owner_only",
        request=request,
    )


# --- Comparative statements ------------------------------------------------------------------------


@transaction.atomic
def create_statement(*, actor, pr, request=None) -> ComparativeStatement:
    ensure_can(actor, "purchase.create")
    pr = _lock(PurchaseRequisition, pr)
    if pr.status != PRStatus.APPROVED:
        raise BusinessRuleError("A comparative statement needs an approved requisition.")
    if ComparativeStatement.objects.filter(requisition=pr).exists():
        raise BusinessRuleError(f"{pr} already has a comparative statement.")
    cs = ComparativeStatement.objects.create(requisition=pr, created_by=actor)
    assign_number(cs, "number", "CS")
    log_activity(actor=actor, action=Action.CREATE, entity=cs, request=request)
    return cs


@transaction.atomic
def add_quotation(
    *, actor, cs, supplier, prices: dict[int, Decimal], reference="", delivery_days=0, request=None
) -> Quotation:
    """`prices` maps requisition-line id -> unit price. Every line must be priced."""
    ensure_can(actor, "purchase.create")
    cs = _lock(ComparativeStatement, cs)
    if cs.status != CSStatus.OPEN:
        raise BusinessRuleError(f"{cs} is decided; no more quotations can be added.")
    if not supplier.is_active:
        raise BusinessRuleError(f"{supplier} is inactive.")
    if cs.quotations.filter(supplier=supplier).exists():
        raise BusinessRuleError(f"{supplier} has already quoted on {cs}.")
    lines = list(cs.requisition.lines.all())
    if set(prices) != {line.pk for line in lines}:
        raise BusinessRuleError("Enter a unit price for every item of the requisition.")
    if any(Decimal(p) < 0 for p in prices.values()):
        raise BusinessRuleError("Prices cannot be negative.")
    quotation = Quotation.objects.create(
        statement=cs, supplier=supplier, reference=reference.strip(), delivery_days=delivery_days
    )
    for line in lines:
        QuotationLine.objects.create(
            quotation=quotation, pr_line=line, unit_price=Decimal(prices[line.pk]).quantize(CENT)
        )
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=cs,
        changes={"quotation": ["", f"{supplier}: {quotation.total:,.2f}"]},
        request=request,
    )
    return quotation


@transaction.atomic
def choose_quotation(*, actor, cs, quotation, justification="", request=None):
    """Pick the winner and create the purchase order (draft) from it. Not the cheapest → justification."""
    ensure_can(actor, "purchase.approve")
    cs = _lock(ComparativeStatement, cs)
    if cs.status != CSStatus.OPEN:
        raise BusinessRuleError(f"{cs} is decided already.")
    if quotation.statement_id != cs.pk:
        raise BusinessRuleError("That quotation belongs to another statement.")
    if cs.created_by_id == actor.pk and not actor.is_admin:
        raise BusinessRuleError("The person who prepared the statement cannot choose the supplier.")
    cheapest = min(cs.quotations.all(), key=lambda q: q.total)
    justification = (justification or "").strip()
    if quotation.total > cheapest.total and not justification:
        raise BusinessRuleError(
            f"{quotation.supplier} is not the cheapest ({cheapest.supplier} quoted {cheapest.total:,.2f}). "
            "Give a justification."
        )
    pr = cs.requisition
    order = po_services.create_po(
        actor=actor,
        supplier=quotation.supplier,
        order_date=timezone.localdate(),
        notes=f"From {pr.number} / {cs.number}",
        lines=[
            {"product": ql.pr_line.product, "quantity": ql.pr_line.quantity, "unit_cost": ql.unit_price}
            for ql in quotation.lines.select_related("pr_line__product")
        ],
        request=request,
    )
    cs.status, cs.chosen, cs.justification = CSStatus.DECIDED, quotation, justification[:500]
    cs.purchase_order, cs.decided_by, cs.decided_at = order, actor, timezone.now()
    cs.save()
    PurchaseRequisition.objects.filter(pk=pr.pk).update(status=PRStatus.ORDERED)
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=cs,
        changes={"chosen": ["", str(quotation.supplier)], "purchase_order": ["", order.po_number or str(order)]},
        request=request,
    )
    return order


# --- Purchase invoices ----------------------------------------------------------------------------------


def _movement_refs(receipt: GoodsReceipt) -> list[str]:
    return [line.stock_movement.reference for line in receipt.lines.select_related("stock_movement")]


def invoiceable(receipts) -> list[GoodsReceipt]:
    """Receipts without an invoice whose value went through accounting (Cr GRNI). Receipts recorded
    before accounting started are already in the opening balance, so they are never invoiced."""
    receipts = list(receipts.filter(invoice__isnull=True).prefetch_related("lines__stock_movement"))
    posted = set(Voucher.objects.filter(source=VoucherSource.GOODS_RECEIPT).values_list("source_ref", flat=True))
    return [r for r in receipts if all(line.stock_movement.reference in posted for line in r.lines.all())]


def receipt_value(receipt: GoodsReceipt) -> Decimal:
    return sum((line.amount for line in receipt.lines.select_related("po_line")), Decimal("0.00"))


@transaction.atomic
def create_invoice(
    *, actor, receipt, supplier_invoice_no, invoice_date, due_date, amount=None, request=None
) -> PurchaseInvoice:
    """Record and post the supplier's invoice for one goods receipt (three-way match)."""
    ensure_can(actor, "purchase.invoice")
    receipt = GoodsReceipt.objects.select_for_update().select_related("purchase_order__supplier").get(pk=receipt.pk)
    if PurchaseInvoice.objects.filter(goods_receipt=receipt).exists():
        raise BusinessRuleError(f"{receipt} is already invoiced.")
    refs = _movement_refs(receipt)
    posted = Voucher.objects.filter(source=VoucherSource.GOODS_RECEIPT, source_ref__in=refs).count()
    if posted < len(refs):
        raise BusinessRuleError(
            f"{receipt} was recorded before accounting started; its value is already in the opening balance, "
            "so it is not invoiced here."
        )
    supplier = receipt.purchase_order.supplier
    if PurchaseInvoice.objects.filter(
        supplier=supplier, supplier_invoice_no__iexact=supplier_invoice_no.strip()
    ).exists():
        raise BusinessRuleError(f"Invoice no. {supplier_invoice_no} of {supplier} is already entered.")
    if due_date < invoice_date:
        raise BusinessRuleError("The due date cannot be before the invoice date.")
    expected = receipt_value(receipt)
    if amount is not None and Decimal(amount).quantize(CENT) != expected:
        raise BusinessRuleError(
            f"The invoice total ({Decimal(amount):,.2f}) does not match the goods received "
            f"at the order price ({expected:,.2f})."
        )
    invoice = PurchaseInvoice.objects.create(
        supplier=supplier,
        goods_receipt=receipt,
        supplier_invoice_no=supplier_invoice_no.strip(),
        invoice_date=invoice_date,
        due_date=due_date,
        amount=expected,
        created_by=actor,
    )
    assign_number(invoice, "number", "PI")
    text = f"{invoice.number} {supplier.name} inv. {invoice.supplier_invoice_no} for {receipt.grn_number}"
    invoice.voucher = gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.PURCHASE_INVOICE,
        source_ref=invoice.number,
        narration=text,
        voucher_date=invoice_date,
        lines=[(gl.GRNI, expected, 0, text), (gl.PAYABLE, 0, expected, text)],
    )
    invoice.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=invoice, changes={"amount": ["", f"{expected:,.2f}"]}, request=request
    )
    return invoice


# --- Supplier payments --------------------------------------------------------------------------------


@transaction.atomic
def pay_supplier(
    *, actor, supplier, bank_account: Account, payment_date, allocations: dict[int, Decimal], reference="", request=None
) -> SupplierPayment:
    """`allocations` maps invoice id -> amount paid now. Posts Dr Accounts payable / Cr bank."""
    ensure_can(actor, "supplier.payment")
    if not (bank_account.is_bank and bank_account.is_active):
        raise BusinessRuleError("Pay from an active bank or cash account.")
    allocations = {k: Decimal(v).quantize(CENT) for k, v in allocations.items() if Decimal(v or 0) != 0}
    if not allocations:
        raise BusinessRuleError("Enter an amount for at least one invoice.")
    invoices = {i.pk: i for i in PurchaseInvoice.objects.select_for_update().filter(pk__in=allocations)}
    if set(invoices) != set(allocations):
        raise BusinessRuleError("Some invoices were not found.")
    for pk, amount in allocations.items():
        invoice = invoices[pk]
        if invoice.supplier_id != supplier.pk:
            raise BusinessRuleError(f"{invoice} belongs to another supplier.")
        if amount < 0:
            raise BusinessRuleError("Amounts cannot be negative.")
        if amount > invoice.outstanding:
            raise BusinessRuleError(f"{invoice}: {amount:,.2f} is more than the {invoice.outstanding:,.2f} still owed.")
    total = sum(allocations.values())
    payment = SupplierPayment.objects.create(
        supplier=supplier,
        payment_date=payment_date,
        bank_account=bank_account,
        reference=reference.strip(),
        amount=total,
        created_by=actor,
    )
    assign_number(payment, "number", "SP")
    for pk, amount in allocations.items():
        invoice = invoices[pk]
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=amount)
        invoice.paid_amount += amount
        invoice.status = InvoiceStatus.PAID if invoice.paid_amount == invoice.amount else InvoiceStatus.PARTIALLY_PAID
        invoice.save(update_fields=["paid_amount", "status"])
    text = f"{payment.number} to {supplier.name}" + (f" ref. {payment.reference}" if payment.reference else "")
    payment.voucher = gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.SUPPLIER_PAYMENT,
        source_ref=payment.number,
        narration=text,
        voucher_date=payment_date,
        lines=[(gl.PAYABLE, total, 0, text), (bank_account.code, 0, total, text)],
    )
    payment.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=payment, changes={"amount": ["", f"{total:,.2f}"]}, request=request
    )
    return payment
