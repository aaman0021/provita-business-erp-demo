"""Store requisition workflow and issuing from the store (WF-8).

Same pattern as purchase orders: every action locks the requisition, checks its state and the
user's permission, changes it, and writes the activity log. Issuing goes through the inventory
service, so stock can never go below zero and every unit issued is in the stock ledger.
"""

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import can, ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.catalog.models import Product
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number
from apps.inventory.models import MovementType, Reason
from apps.inventory.services import apply_movement

from .models import RequisitionLine, SRStatus, StoreIssue, StoreIssueLine, StoreRequisition


class InvalidTransitionError(BusinessRuleError):
    """The requisition is not in a state that allows this action."""


S = SRStatus
TRANSITIONS = {
    "edit": ({S.DRAFT}, None, "requisition.edit_draft"),
    "delete": ({S.DRAFT}, None, "requisition.edit_draft"),
    "submit": ({S.DRAFT}, S.SUBMITTED, "requisition.submit"),
    "approve": ({S.SUBMITTED}, S.APPROVED, "requisition.approve"),
    "reject": ({S.SUBMITTED}, S.REJECTED, "requisition.approve"),
    "revise": ({S.REJECTED}, S.DRAFT, "requisition.edit_draft"),
    "cancel": ({S.SUBMITTED, S.APPROVED, S.REJECTED}, S.CANCELLED, "requisition.cancel"),
    "close": ({S.PARTIALLY_ISSUED}, S.CLOSED, "requisition.close"),
    "issue": ({S.APPROVED, S.PARTIALLY_ISSUED}, None, "requisition.issue"),
}
_PAST = {
    "edit": "edited",
    "delete": "deleted",
    "submit": "submitted",
    "approve": "approved",
    "reject": "rejected",
    "revise": "reopened",
    "cancel": "cancelled",
    "close": "closed",
    "issue": "issued",
}


def allowed_actions(user, sr: StoreRequisition) -> set[str]:
    return {
        action
        for action, (states, _, permission) in TRANSITIONS.items()
        if sr.status in states and can(user, permission, sr)
    }


def _lock(sr) -> StoreRequisition:
    return StoreRequisition.objects.select_for_update().get(pk=sr.pk)


def _check(actor, sr, action) -> None:
    states, _, permission = TRANSITIONS[action]
    ensure_can(actor, permission, sr)
    if sr.status not in states:
        raise InvalidTransitionError(f"{sr} is {sr.get_status_display().lower()}; it cannot be {_PAST[action]} now.")


def _reason(text, what) -> str:
    text = (text or "").strip()
    if not text:
        raise BusinessRuleError(f"Please give a reason for the {what}.")
    return text[:500]


def _validate_lines(lines: list[dict]) -> list[dict]:
    """Lines: [{"product": Product, "quantity": int, "remarks": str}, ...]."""
    if not lines:
        raise BusinessRuleError("Add at least one item.")
    seen, clean = set(), []
    for line in lines:
        product: Product = line["product"]
        if product.pk in seen:
            raise BusinessRuleError(f"{product.sku} appears more than once. Use one line per item.")
        seen.add(product.pk)
        if not product.is_active:
            raise BusinessRuleError(f"{product.sku} is inactive and cannot be requested.")
        clean.append(
            {"product": product, "quantity_requested": line["quantity"], "remarks": (line.get("remarks") or "")[:200]}
        )
    return clean


def _write_lines(sr, lines) -> None:
    sr.lines.all().delete()  # drafts only: nothing has been issued
    for line in lines:
        item = RequisitionLine(requisition=sr, **line)
        item.full_clean(exclude=["requisition"])
        item.save()


# --- Create / edit ------------------------------------------------------------------------------


@transaction.atomic
def create_requisition(*, actor, department, purpose, lines, required_date=None, request=None):
    ensure_can(actor, "requisition.create")
    clean = _validate_lines(lines)
    sr = StoreRequisition(created_by=actor, department=department, purpose=purpose, required_date=required_date)
    sr.full_clean(exclude=["sr_number"])
    sr.save()
    assign_number(sr, "sr_number", "SR")
    _write_lines(sr, clean)
    log_activity(actor=actor, action=Action.CREATE, entity=sr, request=request)
    return sr


@transaction.atomic
def update_requisition(*, actor, sr, department, purpose, lines, required_date=None, request=None):
    sr = _lock(sr)
    _check(actor, sr, "edit")
    clean = _validate_lines(lines)
    sr.department, sr.purpose, sr.required_date = department, purpose, required_date
    sr.full_clean(exclude=["sr_number"])
    sr.save()
    _write_lines(sr, clean)
    log_activity(actor=actor, action=Action.UPDATE, entity=sr, request=request)
    return sr


@transaction.atomic
def delete_draft(*, actor, sr, request=None) -> None:
    sr = _lock(sr)
    _check(actor, sr, "delete")
    log_activity(actor=actor, action=Action.DELETE, entity=sr, entity_repr=str(sr), request=request)
    sr.delete()


# --- Workflow -------------------------------------------------------------------------------------


@transaction.atomic
def submit_requisition(*, actor, sr, request=None):
    sr = _lock(sr)
    _check(actor, sr, "submit")
    lines = list(sr.lines.select_related("product"))
    if not lines:
        raise BusinessRuleError("Add at least one item before submitting.")
    inactive = [line.product.sku for line in lines if not line.product.is_active]
    if inactive:
        raise BusinessRuleError(f"These items are inactive: {', '.join(inactive)}.")
    sr.status, sr.submitted_at = S.SUBMITTED, timezone.now()
    sr.save(update_fields=["status", "submitted_at", "updated_at"])
    log_activity(actor=actor, action=Action.SR_SUBMIT, entity=sr, request=request)
    return sr


@transaction.atomic
def approve_requisition(*, actor, sr, request=None):
    sr = _lock(sr)
    _check(actor, sr, "approve")
    sr.status, sr.decided_by, sr.decided_at, sr.rejection_reason = S.APPROVED, actor, timezone.now(), ""
    sr.save(update_fields=["status", "decided_by", "decided_at", "rejection_reason", "updated_at"])
    log_activity(actor=actor, action=Action.SR_APPROVE, entity=sr, request=request)
    return sr


@transaction.atomic
def reject_requisition(*, actor, sr, reason, request=None):
    sr = _lock(sr)
    _check(actor, sr, "reject")
    sr.rejection_reason = _reason(reason, "rejection")
    sr.status, sr.decided_by, sr.decided_at = S.REJECTED, actor, timezone.now()
    sr.save(update_fields=["status", "decided_by", "decided_at", "rejection_reason", "updated_at"])
    log_activity(
        actor=actor,
        action=Action.SR_REJECT,
        entity=sr,
        changes={"reason": [None, sr.rejection_reason]},
        request=request,
    )
    return sr


@transaction.atomic
def revise_requisition(*, actor, sr, request=None):
    sr = _lock(sr)
    _check(actor, sr, "revise")
    sr.status = S.DRAFT
    sr.save(update_fields=["status", "updated_at"])
    log_activity(actor=actor, action=Action.SR_REVISE, entity=sr, request=request)
    return sr


@transaction.atomic
def cancel_requisition(*, actor, sr, reason, request=None):
    sr = _lock(sr)
    _check(actor, sr, "cancel")
    if sr.has_issues:
        raise InvalidTransitionError(f"{sr} has already been partly issued; close it instead.")
    sr.close_reason = _reason(reason, "cancellation")
    sr.status, sr.closed_by, sr.closed_at = S.CANCELLED, actor, timezone.now()
    sr.save(update_fields=["status", "closed_by", "closed_at", "close_reason", "updated_at"])
    log_activity(
        actor=actor, action=Action.SR_CANCEL, entity=sr, changes={"reason": [None, sr.close_reason]}, request=request
    )
    return sr


@transaction.atomic
def close_requisition(*, actor, sr, reason, request=None):
    sr = _lock(sr)
    _check(actor, sr, "close")
    sr.close_reason = _reason(reason, "closing")
    sr.status, sr.closed_by, sr.closed_at = S.CLOSED, actor, timezone.now()
    sr.save(update_fields=["status", "closed_by", "closed_at", "close_reason", "updated_at"])
    log_activity(
        actor=actor, action=Action.SR_CLOSE, entity=sr, changes={"reason": [None, sr.close_reason]}, request=request
    )
    return sr


# --- Issuing from the store -----------------------------------------------------------------------


@transaction.atomic
def issue_against_requisition(*, actor, sr, quantities: dict[int, int], issued_date, remarks="", request=None):
    """Hand out goods for an approved requisition — all lines or none.

    `quantities` maps RequisitionLine id -> quantity issued now (0 = nothing for that line).
    The requester cannot issue their own requisition (unless Administrator).
    """
    sr = _lock(sr)
    _check(actor, sr, "issue")
    lines = {
        line.pk: line
        for line in RequisitionLine.objects.select_for_update().select_related("product").filter(requisition=sr)
    }
    if set(quantities) - set(lines):
        raise BusinessRuleError("Some lines do not belong to this requisition.")
    to_issue = {}
    for line_id, qty in quantities.items():
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0:
            raise BusinessRuleError("Issued quantities must be whole numbers of 0 or more.")
        if qty == 0:
            continue
        line = lines[line_id]
        if qty > line.outstanding:
            raise BusinessRuleError(f"{line.product.sku}: {qty} issued but only {line.outstanding} still requested.")
        if not line.product.is_active:
            raise BusinessRuleError(f"{line.product.sku} is inactive and cannot be issued (BR-08).")
        to_issue[line_id] = qty
    if not to_issue:
        raise BusinessRuleError("Enter an issued quantity for at least one line.")

    issue = StoreIssue(requisition=sr, issued_date=issued_date, issued_by=actor, remarks=(remarks or "").strip())
    issue.full_clean(exclude=["issue_number"])
    issue.save()
    assign_number(issue, "issue_number", "SI")

    for line_id, qty in to_issue.items():
        line = lines[line_id]
        movement = apply_movement(  # raises InsufficientStockError -> everything rolls back
            actor=actor,
            product_id=line.product_id,
            movement_type=MovementType.ISSUE,
            quantity=qty,
            reason=Reason.INTERNAL_USE,
            note=f"{issue.issue_number} / {sr.sr_number} ({sr.department})",
        )
        StoreIssueLine.objects.create(issue=issue, requisition_line=line, quantity=qty, stock_movement=movement)
        line.quantity_issued += qty
        line.save(update_fields=["quantity_issued"])

    sr.status = S.ISSUED if all(line.outstanding == 0 for line in lines.values()) else S.PARTIALLY_ISSUED
    sr.save(update_fields=["status", "updated_at"])
    log_activity(
        actor=actor,
        action=Action.SR_ISSUE,
        entity=sr,
        changes={
            "issue": [None, f"{issue.issue_number}: {sum(to_issue.values())} units"],
            "status": [None, sr.get_status_display()],
        },
        request=request,
    )
    return issue
