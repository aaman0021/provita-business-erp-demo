"""Purchase order workflow and goods receiving (WF-6).

State machine (doc 04 §1, revised with an explicit REJECTED state):

    DRAFT --submit--> SUBMITTED --approve--> APPROVED --receive--> PARTIALLY_RECEIVED --receive--> RECEIVED
      ^                   |                     |                          |
      |                 reject                cancel                     close
      |                   v                     v                          v
      +----revise----- REJECTED --cancel--> CANCELLED                    CLOSED

Every action locks the PO row first, re-checks the state, then changes it, so two people acting
on the same PO at the same time cannot both succeed (EC-03, EC-04).
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.catalog.models import Product
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number
from apps.inventory.models import MovementType, Reason
from apps.inventory.services import apply_movement, default_receiving_warehouse

from .models import GoodsReceipt, GoodsReceiptLine, POStatus, PurchaseOrder, PurchaseOrderLine


class InvalidTransitionError(BusinessRuleError):
    """The PO is not in a state that allows this action (HTTP 409 in the API)."""


S = POStatus
# action -> (states it is allowed from, state after it, permission action)
TRANSITIONS = {
    "edit": ({S.DRAFT}, None, "purchase.edit_draft"),
    "delete": ({S.DRAFT}, None, "purchase.edit_draft"),
    "submit": ({S.DRAFT}, S.SUBMITTED, "purchase.submit"),
    "approve": ({S.SUBMITTED}, S.APPROVED, "purchase.approve"),
    "reject": ({S.SUBMITTED}, S.REJECTED, "purchase.approve"),
    "revise": ({S.REJECTED}, S.DRAFT, "purchase.edit_draft"),
    "cancel": ({S.SUBMITTED, S.APPROVED, S.REJECTED}, S.CANCELLED, "purchase.cancel"),
    "close": ({S.PARTIALLY_RECEIVED}, S.CLOSED, "purchase.close"),
    "receive": ({S.APPROVED, S.PARTIALLY_RECEIVED}, None, "purchase.receive"),
}


def allowed_actions(user, po: PurchaseOrder) -> set[str]:
    """Actions this user may perform on this PO right now (used to show buttons)."""
    from apps.accounts.permissions import can

    return {
        action
        for action, (states, _, permission) in TRANSITIONS.items()
        if po.status in states and can(user, permission, po)
    }


def _lock(po: PurchaseOrder) -> PurchaseOrder:
    return PurchaseOrder.objects.select_for_update().select_related("supplier").get(pk=po.pk)


def _check(actor, po: PurchaseOrder, action: str) -> None:
    states, _, permission = TRANSITIONS[action]
    ensure_can(actor, permission, po)
    if po.status not in states:
        raise InvalidTransitionError(f"{po} is {po.get_status_display().lower()}; it cannot be {_PAST[action]} now.")


_PAST = {
    "edit": "edited",
    "delete": "deleted",
    "submit": "submitted",
    "approve": "approved",
    "reject": "rejected",
    "revise": "reopened",
    "cancel": "cancelled",
    "close": "closed",
    "receive": "received",
}


def _require_reason(reason: str, what: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError(f"Please give a reason for the {what}.")
    return reason[:500]


# --- Create / edit drafts -------------------------------------------------------------------


def _validate_lines(lines: list[dict]) -> list[dict]:
    """Lines: [{"product": Product, "quantity": int, "unit_cost": Decimal | None}, ...]."""
    if not lines:
        raise BusinessRuleError("Add at least one product line.")
    seen = set()
    clean = []
    for line in lines:
        product: Product = line["product"]
        if product.pk in seen:
            raise BusinessRuleError(f"{product.sku} appears more than once. Use one line per product (BR-12).")
        seen.add(product.pk)
        if not product.is_active:
            raise BusinessRuleError(f"{product.sku} is inactive and cannot be ordered.")
        cost = line.get("unit_cost")
        clean.append(
            {
                "product": product,
                "quantity_ordered": line["quantity"],
                "unit_cost": product.cost_price if cost in (None, "") else Decimal(cost),
            }
        )
    return clean


def _write_lines(po: PurchaseOrder, lines: list[dict]) -> None:
    po.lines.all().delete()  # only ever called on DRAFT POs, which have no receipts
    for line in lines:
        item = PurchaseOrderLine(purchase_order=po, **line)
        item.full_clean(exclude=["purchase_order"])
        item.save()


@transaction.atomic
def create_po(*, actor, supplier, order_date, lines, expected_date=None, notes="", request=None) -> PurchaseOrder:
    ensure_can(actor, "purchase.create")
    if not supplier.is_active:
        raise BusinessRuleError(f"Supplier {supplier} is inactive (BR-10).")
    clean_lines = _validate_lines(lines)
    po = PurchaseOrder(
        supplier=supplier, order_date=order_date, expected_date=expected_date, notes=notes, created_by=actor
    )
    po.full_clean(exclude=["po_number"])
    po.save()
    assign_number(po, "po_number", "PO")
    _write_lines(po, clean_lines)
    log_activity(actor=actor, action=Action.CREATE, entity=po, request=request)
    return po


@transaction.atomic
def update_po(*, actor, po, supplier, order_date, lines, expected_date=None, notes="", request=None):
    po = _lock(po)
    _check(actor, po, "edit")
    if not supplier.is_active:
        raise BusinessRuleError(f"Supplier {supplier} is inactive (BR-10).")
    clean_lines = _validate_lines(lines)
    po.supplier, po.order_date, po.expected_date, po.notes = supplier, order_date, expected_date, notes
    po.full_clean(exclude=["po_number"])
    po.save()
    _write_lines(po, clean_lines)
    log_activity(actor=actor, action=Action.UPDATE, entity=po, request=request)
    return po


@transaction.atomic
def delete_draft(*, actor, po, request=None) -> None:
    po = _lock(po)
    _check(actor, po, "delete")
    label = str(po)
    log_activity(actor=actor, action=Action.DELETE, entity=po, entity_repr=label, request=request)
    po.delete()


# --- Workflow actions -----------------------------------------------------------------------


@transaction.atomic
def submit_po(*, actor, po, request=None) -> PurchaseOrder:
    po = _lock(po)
    _check(actor, po, "submit")
    lines = list(po.lines.select_related("product"))
    if not lines:
        raise BusinessRuleError("A purchase order needs at least one line before it is submitted (EC-13).")
    if not po.supplier.is_active:
        raise BusinessRuleError(f"Supplier {po.supplier} is inactive (BR-10).")
    inactive = [line.product.sku for line in lines if not line.product.is_active]
    if inactive:
        raise BusinessRuleError(f"These products are inactive: {', '.join(inactive)} (EC-17).")
    po.status, po.submitted_at = S.SUBMITTED, timezone.now()
    po.save(update_fields=["status", "submitted_at", "updated_at"])
    log_activity(actor=actor, action=Action.PO_SUBMIT, entity=po, request=request)
    return po


@transaction.atomic
def approve_po(*, actor, po, request=None) -> PurchaseOrder:
    po = _lock(po)
    _check(actor, po, "approve")
    po.status, po.decided_by, po.decided_at, po.rejection_reason = S.APPROVED, actor, timezone.now(), ""
    po.save(update_fields=["status", "decided_by", "decided_at", "rejection_reason", "updated_at"])
    log_activity(actor=actor, action=Action.PO_APPROVE, entity=po, request=request)
    return po


@transaction.atomic
def reject_po(*, actor, po, reason, request=None) -> PurchaseOrder:
    po = _lock(po)
    _check(actor, po, "reject")
    po.rejection_reason = _require_reason(reason, "rejection")
    po.status, po.decided_by, po.decided_at = S.REJECTED, actor, timezone.now()
    po.save(update_fields=["status", "decided_by", "decided_at", "rejection_reason", "updated_at"])
    log_activity(
        actor=actor,
        action=Action.PO_REJECT,
        entity=po,
        changes={"reason": [None, po.rejection_reason]},
        request=request,
    )
    return po


@transaction.atomic
def revise_po(*, actor, po, request=None) -> PurchaseOrder:
    """Reopen a rejected PO as a draft so it can be corrected and submitted again."""
    po = _lock(po)
    _check(actor, po, "revise")
    po.status = S.DRAFT
    po.save(update_fields=["status", "updated_at"])
    log_activity(actor=actor, action=Action.PO_REVISE, entity=po, request=request)
    return po


@transaction.atomic
def cancel_po(*, actor, po, reason, request=None) -> PurchaseOrder:
    """Cancel only if nothing has been received yet (BR-15)."""
    po = _lock(po)
    _check(actor, po, "cancel")
    if po.has_receipts:
        raise InvalidTransitionError(f"{po} has received goods; close it instead of cancelling.")
    po.close_reason = _require_reason(reason, "cancellation")
    po.status, po.closed_by, po.closed_at = S.CANCELLED, actor, timezone.now()
    po.save(update_fields=["status", "closed_by", "closed_at", "close_reason", "updated_at"])
    log_activity(
        actor=actor, action=Action.PO_CANCEL, entity=po, changes={"reason": [None, po.close_reason]}, request=request
    )
    return po


@transaction.atomic
def close_po(*, actor, po, reason, request=None) -> PurchaseOrder:
    """Short-close a partially received PO when the rest will not be delivered."""
    po = _lock(po)
    _check(actor, po, "close")
    po.close_reason = _require_reason(reason, "closing")
    po.status, po.closed_by, po.closed_at = S.CLOSED, actor, timezone.now()
    po.save(update_fields=["status", "closed_by", "closed_at", "close_reason", "updated_at"])
    log_activity(
        actor=actor, action=Action.PO_CLOSE, entity=po, changes={"reason": [None, po.close_reason]}, request=request
    )
    return po


# --- Receiving goods ------------------------------------------------------------------------


@transaction.atomic
def receive_goods(
    *, actor, po, quantities: dict[int, int], received_date, warehouse=None, request=None, **delivery
) -> GoodsReceipt:
    """Record a delivery (GRN) and add the goods to stock — all lines or none (EC-15).

    `quantities` maps PurchaseOrderLine id -> quantity received now (0 = nothing for that line).
    `delivery` may contain delivery_challan_no, vehicle_no, driver_name, driver_phone, remarks.
    """
    po = _lock(po)
    _check(actor, po, "receive")
    lines = {line.pk: line for line in PurchaseOrderLine.objects.select_for_update().filter(purchase_order=po)}

    unknown = set(quantities) - set(lines)
    if unknown:
        raise BusinessRuleError("Some lines do not belong to this purchase order.")
    to_receive = {}
    for line_id, qty in quantities.items():
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0:
            raise BusinessRuleError("Received quantities must be whole numbers of 0 or more.")
        if qty == 0:
            continue
        line = lines[line_id]
        if qty > line.outstanding:
            raise BusinessRuleError(
                f"{line.product.sku}: {qty} received but only {line.outstanding} outstanding. "
                "Over-delivery is not accepted (BR-14, D8)."
            )
        to_receive[line_id] = qty
    if not to_receive:
        raise BusinessRuleError("Enter a received quantity for at least one line (EC-16).")

    allowed_delivery = {"delivery_challan_no", "vehicle_no", "driver_name", "driver_phone", "remarks"}
    warehouse = warehouse or default_receiving_warehouse()
    receipt = GoodsReceipt(
        purchase_order=po,
        warehouse=warehouse,
        received_date=received_date,
        received_by=actor,
        **{k: (v or "").strip() for k, v in delivery.items() if k in allowed_delivery},
    )
    receipt.full_clean(exclude=["grn_number"])
    receipt.save()
    assign_number(receipt, "grn_number", "GRN")

    for line_id, qty in to_receive.items():
        line = lines[line_id]
        movement = apply_movement(
            actor=actor,
            product_id=line.product_id,
            movement_type=MovementType.RECEIPT,
            quantity=qty,
            reason=Reason.PURCHASE,
            note=f"{receipt.grn_number} / {po.po_number}",
            warehouse=warehouse,
            unit_cost=line.unit_cost,  # valued at the order price (Dr Inventory, Cr Goods received not invoiced)
        )
        GoodsReceiptLine.objects.create(receipt=receipt, po_line=line, quantity=qty, stock_movement=movement)
        line.quantity_received += qty
        line.save(update_fields=["quantity_received"])

    fully = all(line.outstanding == 0 for line in lines.values())
    po.status = S.RECEIVED if fully else S.PARTIALLY_RECEIVED
    po.save(update_fields=["status", "updated_at"])
    log_activity(
        actor=actor,
        action=Action.PO_RECEIVE,
        entity=po,
        changes={
            "receipt": [None, f"{receipt.grn_number}: {sum(to_receive.values())} units"],
            "status": [None, po.get_status_display()],
        },
        request=request,
    )
    return receipt
