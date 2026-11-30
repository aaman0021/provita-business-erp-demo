"""Stock services — the ONLY code allowed to change Product.quantity_on_hand and StockBalance (BR-03).

Every change runs inside one database transaction and locks the product row first, then its balance in
the warehouse (SELECT ... FOR UPDATE), so two people moving the same product at the same time are handled
one after the other and stock can never go below zero — in total or in any warehouse (EC-01, SEC-17).

Stock is kept per warehouse (week 1 of the structure plan). Callers that do not name a warehouse use the
default warehouse, so documents built before warehouses existed keep working unchanged.
"""

from dataclasses import dataclass

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import VoucherSource
from apps.accounts.models import ApprovalDocument
from apps.accounts.permissions import ensure_can
from apps.accounts.services import approval_rule, ensure_can_approve
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.catalog.models import MAX_QUANTITY, Product
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number

from .models import (
    OUTBOUND_TYPES,
    REASONS_BY_TYPE,
    DocStatus,
    MovementType,
    Reason,
    StockBalance,
    StockDamage,
    StockMovement,
    StockTransfer,
    StockTransferLine,
    TransferKind,
    Warehouse,
    WarehouseKind,
)


class InsufficientStockError(BusinessRuleError):
    """Raised when a movement would take stock below zero (BR-04)."""


def _validate(movement_type: str, quantity, reason: str, note: str) -> None:
    if not isinstance(quantity, int) or isinstance(quantity, bool):
        raise BusinessRuleError("Quantity must be a whole number.")
    if not 1 <= quantity <= MAX_QUANTITY:
        raise BusinessRuleError(f"Quantity must be between 1 and {MAX_QUANTITY:,}.")
    if reason not in REASONS_BY_TYPE[movement_type]:
        allowed = ", ".join(Reason(r).label for r in REASONS_BY_TYPE[movement_type])
        raise BusinessRuleError(
            f"'{Reason(reason).label if reason in Reason.values else reason}' is not a valid reason for "
            f"{MovementType(movement_type).label.lower()}. Choose one of: {allowed}."
        )
    if reason == Reason.OTHER and not (note or "").strip():
        raise BusinessRuleError("Please add a note when the reason is 'Other'.")


MAIN_WAREHOUSE = {"code": "WH-MAIN", "name": "Main Warehouse", "kind": WarehouseKind.STORAGE, "is_default": True}


def default_warehouse() -> Warehouse:
    warehouse = Warehouse.objects.filter(is_default=True, is_active=True).first()
    if warehouse is None and not Warehouse.objects.exists():
        # A database without any warehouse (fresh installation): create the Main Warehouse, exactly as the
        # migration does for existing data, so stock can always be recorded somewhere.
        warehouse, _ = Warehouse.objects.get_or_create(code=MAIN_WAREHOUSE["code"], defaults=MAIN_WAREHOUSE)
    if warehouse is None:
        raise BusinessRuleError("No default warehouse is set. An Administrator must choose one under Warehouse.")
    return warehouse


def default_receiving_warehouse() -> Warehouse:
    """Where goods receipts go when no warehouse is chosen: an active receiving area, else the default."""
    return (
        Warehouse.objects.filter(kind=WarehouseKind.RECEIVING, is_active=True).order_by("name").first()
        or default_warehouse()
    )


# Accounting for stock movements (D16): which accounts a movement debits and credits, by type and reason.
# Transfers move stock between warehouses without changing its value, so they post nothing.
def _gl_accounts(movement_type: str, reason: str) -> tuple[str, str] | None:
    if movement_type == MovementType.RECEIPT:
        return gl.INVENTORY, gl.GRNI
    if movement_type == MovementType.ISSUE:
        return (gl.COGS if reason == Reason.DISPATCH else gl.CONSUMPTION), gl.INVENTORY
    if movement_type == MovementType.ADJUSTMENT_IN:
        return gl.INVENTORY, (gl.CAPITAL if reason == Reason.OPENING_BALANCE else gl.STOCK_ADJUSTMENTS)
    if movement_type == MovementType.ADJUSTMENT_OUT:
        return (gl.STOCK_LOSSES if reason in (Reason.DAMAGED, Reason.EXPIRED) else gl.STOCK_ADJUSTMENTS), gl.INVENTORY
    return None


def _post_stock_value(actor, movement: StockMovement, product: Product, unit_cost) -> None:
    accounts = _gl_accounts(movement.movement_type, movement.reason)
    if accounts is None:
        return
    value = (unit_cost if unit_cost is not None else product.cost_price) * abs(movement.quantity)
    debit_account, credit_account = accounts
    text = f"{movement.reference} {product.sku} {movement.quantity:+d} ({movement.get_reason_display()})"
    gl.post_system_voucher(
        actor=actor,
        source=(
            VoucherSource.GOODS_RECEIPT
            if movement.movement_type == MovementType.RECEIPT
            else VoucherSource.DELIVERY
            if movement.reason == Reason.DISPATCH
            else VoucherSource.STOCK
        ),
        source_ref=movement.reference,
        narration=f"Stock: {text}. {movement.note}".strip(),
        lines=[(debit_account, value, 0, text), (credit_account, 0, value, text)],
    )


def apply_movement(
    *,
    actor,
    product_id: int,
    movement_type: str,
    quantity: int,
    reason: str,
    note: str = "",
    warehouse=None,
    unit_cost=None,
) -> StockMovement:
    """Lock the product and its warehouse balance, check the result, write the movement and both new
    balances (product total and warehouse).

    Must be called inside transaction.atomic(). `quantity` is always positive; the sign comes from the
    movement type. `warehouse` defaults to the default warehouse.
    """
    _validate(movement_type, quantity, reason, note)
    warehouse = warehouse or default_warehouse()
    signed = -quantity if movement_type in OUTBOUND_TYPES else quantity
    if signed > 0 and not Warehouse.objects.filter(pk=warehouse.pk, is_active=True).exists():
        raise BusinessRuleError(f"{warehouse} is inactive and cannot receive stock.")
    product = Product.objects.select_for_update().get(pk=product_id)
    balance, _ = StockBalance.objects.select_for_update().get_or_create(warehouse=warehouse, product=product)
    new_total = product.quantity_on_hand + signed
    new_balance = balance.quantity + signed
    if new_balance < 0 or new_total < 0:
        raise InsufficientStockError(
            f"Not enough stock of {product.sku} in {warehouse.name}: {balance.quantity} {product.unit} there, "
            f"{quantity} requested."
        )
    movement = StockMovement.objects.create(
        product=product,
        warehouse=warehouse,
        movement_type=movement_type,
        quantity=signed,
        balance_after=new_total,
        warehouse_balance_after=new_balance,
        reason=reason,
        note=(note or "").strip(),
        performed_by=actor,
    )
    StockBalance.objects.filter(pk=balance.pk).update(quantity=new_balance)
    Product.objects.filter(pk=product.pk).update(quantity_on_hand=new_total)
    _post_stock_value(actor, movement, product, unit_cost)  # same transaction: stock and books agree
    return movement


def _log(actor, action, movement: StockMovement, old_balance: int, request) -> None:
    log_activity(
        actor=actor,
        action=action,
        entity=movement.product,
        changes={
            "quantity_on_hand": [str(old_balance), str(movement.balance_after)],
            "movement": [
                None,
                f"{movement.reference} {movement.quantity:+d} in {movement.warehouse.code} "
                f"({movement.get_reason_display()})",
            ],
        },
        request=request,
    )


@transaction.atomic
def issue_stock(
    *, actor, product: Product, quantity: int, reason: str, note: str = "", warehouse=None, request=None
) -> StockMovement:
    """Take stock out of the store (dispatch, internal use…). Product must be active (BR-08)."""
    ensure_can(actor, "stock.issue")
    current = Product.objects.select_for_update().get(pk=product.pk)
    if not current.is_active:
        raise BusinessRuleError(f"{current.sku} is inactive and cannot be issued.")
    old_balance = current.quantity_on_hand
    movement = apply_movement(
        actor=actor,
        product_id=current.pk,
        movement_type=MovementType.ISSUE,
        quantity=quantity,
        reason=reason,
        note=note,
        warehouse=warehouse,
    )
    _log(actor, Action.STOCK_ISSUE, movement, old_balance, request)
    return movement


@transaction.atomic
def adjust_stock(
    *, actor, product: Product, direction: str, quantity: int, reason: str, note: str = "", warehouse=None, request=None
) -> StockMovement:
    """Correct stock up ("IN") or down ("OUT"). Inactive products can only be adjusted OUT (BR-08)."""
    ensure_can(actor, "stock.adjust")
    if direction not in ("IN", "OUT"):
        raise BusinessRuleError("Direction must be IN or OUT.")
    current = Product.objects.select_for_update().get(pk=product.pk)
    if direction == "IN" and not current.is_active:
        raise BusinessRuleError(f"{current.sku} is inactive: stock can only be adjusted out.")
    old_balance = current.quantity_on_hand
    movement = apply_movement(
        actor=actor,
        product_id=current.pk,
        movement_type=MovementType.ADJUSTMENT_IN if direction == "IN" else MovementType.ADJUSTMENT_OUT,
        quantity=quantity,
        reason=reason,
        note=note,
        warehouse=warehouse,
    )
    _log(actor, Action.STOCK_ADJUST, movement, old_balance, request)
    return movement


# --- Integrity check (INV-1, INV-2, INV-5) --------------------------------------------------


@dataclass
class IntegrityProblem:
    sku: str
    on_hand: int
    ledger_total: int
    last_balance: int | None
    warehouse: str = ""

    def __str__(self):
        where = f" in {self.warehouse}" if self.warehouse else ""
        return (
            f"{self.sku}{where}: on hand {self.on_hand}, ledger total {self.ledger_total}, "
            f"last balance {self.last_balance}"
        )


def check_stock_integrity() -> list[IntegrityProblem]:
    """Every product whose stored stock disagrees with its movement ledger — in total (INV-1, INV-2, INV-5)
    and per warehouse (each StockBalance = its movements; the balances add up to the product total)."""
    totals = dict(
        StockMovement.objects.order_by()
        .values("product_id")
        .annotate(total=Sum("quantity"))
        .values_list("product_id", "total")
    )
    problems = []
    for product in Product.objects.order_by("sku"):
        ledger_total = totals.get(product.pk, 0)
        last = product.movements.order_by("-created_at", "-id").values_list("balance_after", flat=True).first()
        expected_last = ledger_total if last is not None else None
        held = product.balances.aggregate(total=Sum("quantity"))["total"] or 0
        if (
            product.quantity_on_hand != ledger_total
            or product.quantity_on_hand < 0
            or last != expected_last
            or held != product.quantity_on_hand
        ):
            problems.append(IntegrityProblem(product.sku, product.quantity_on_hand, ledger_total, last))

    per_warehouse = {
        (row["product_id"], row["warehouse_id"]): row["total"]
        for row in StockMovement.objects.order_by().values("product_id", "warehouse_id").annotate(total=Sum("quantity"))
    }
    balances = {(b.product_id, b.warehouse_id): b for b in StockBalance.objects.select_related("product", "warehouse")}
    for key in set(per_warehouse) | set(balances):
        balance = balances.get(key)
        held = balance.quantity if balance else 0
        ledger = per_warehouse.get(key, 0)
        last = (
            StockMovement.objects.filter(product_id=key[0], warehouse_id=key[1])
            .order_by("-created_at", "-id")
            .values_list("warehouse_balance_after", flat=True)
            .first()
        )
        if held != ledger or (last is not None and last != ledger):
            sku = balance.product.sku if balance else Product.objects.get(pk=key[0]).sku
            code = balance.warehouse.code if balance else Warehouse.objects.get(pk=key[1]).code
            problems.append(IntegrityProblem(sku, held, ledger, last, code))
    return problems


# --- Transfers and putaway ---------------------------------------------------------------------------


def _lines_value(lines) -> "Decimal":  # noqa: F821  (value for the approval policy)
    from decimal import Decimal

    return sum((line["product"].cost_price * line["quantity"] for line in lines), Decimal("0.00"))


def _check_available(warehouse: Warehouse, product: Product, quantity: int) -> None:
    held = (
        StockBalance.objects.filter(warehouse=warehouse, product=product).values_list("quantity", flat=True).first()
        or 0
    )
    if quantity > held:
        raise InsufficientStockError(
            f"Not enough stock of {product.sku} in {warehouse.name}: {held} {product.unit} there, {quantity} requested."
        )


@transaction.atomic
def create_transfer(
    *,
    actor,
    kind: str,
    from_warehouse: Warehouse,
    to_warehouse: Warehouse,
    lines: list[dict],
    transfer_date=None,
    reference: str = "",
    note: str = "",
    request=None,
) -> StockTransfer:
    """Create a stock transfer (or a putaway: receiving area -> storage). Posted at once unless the
    approval policy requires approval; then it waits, and the stock moves only when it is approved."""
    ensure_can(actor, "stock.transfer")
    if from_warehouse.pk == to_warehouse.pk:
        raise BusinessRuleError("Choose two different warehouses.")
    if not Warehouse.objects.filter(pk=to_warehouse.pk, is_active=True).exists():
        raise BusinessRuleError(f"{to_warehouse} is inactive and cannot receive stock.")
    if kind == TransferKind.PUTAWAY and (
        from_warehouse.kind != WarehouseKind.RECEIVING or to_warehouse.kind != WarehouseKind.STORAGE
    ):
        raise BusinessRuleError("A putaway moves goods from a receiving area into a storage warehouse.")
    if not lines:
        raise BusinessRuleError("Add at least one item.")
    seen = set()
    for line in lines:
        product, quantity = line["product"], line["quantity"]
        if product.pk in seen:
            raise BusinessRuleError(f"{product.sku} appears more than once. Use one line per item.")
        seen.add(product.pk)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= MAX_QUANTITY:
            raise BusinessRuleError(f"{product.sku}: quantity must be a whole number from 1 to {MAX_QUANTITY:,}.")
        _check_available(from_warehouse, product, quantity)

    transfer = StockTransfer.objects.create(
        kind=kind,
        from_warehouse=from_warehouse,
        to_warehouse=to_warehouse,
        transfer_date=transfer_date or timezone.localdate(),
        reference=(reference or "").strip(),
        note=(note or "").strip(),
        created_by=actor,
    )
    assign_number(transfer, "number", "PUT" if kind == TransferKind.PUTAWAY else "TRF")
    for line in lines:
        StockTransferLine.objects.create(transfer=transfer, product=line["product"], quantity=line["quantity"])
    log_activity(actor=actor, action=Action.CREATE, entity=transfer, request=request)

    needed, _ = approval_rule(ApprovalDocument.STOCK_TRANSFER, _lines_value(lines))
    if not needed:
        _post_transfer(actor, transfer, request)
    return transfer


def _post_transfer(actor, transfer: StockTransfer, request) -> None:
    reason = Reason.PUTAWAY if transfer.kind == TransferKind.PUTAWAY else Reason.TRANSFER
    for line in transfer.lines.select_related("product").order_by("id"):
        note = f"{transfer.number}: {transfer.from_warehouse.code} → {transfer.to_warehouse.code}"
        line.out_movement = apply_movement(
            actor=actor,
            product_id=line.product_id,
            movement_type=MovementType.TRANSFER_OUT,
            quantity=line.quantity,
            reason=reason,
            note=note,
            warehouse=transfer.from_warehouse,
        )
        line.in_movement = apply_movement(
            actor=actor,
            product_id=line.product_id,
            movement_type=MovementType.TRANSFER_IN,
            quantity=line.quantity,
            reason=reason,
            note=note,
            warehouse=transfer.to_warehouse,
        )
        line.save(update_fields=["out_movement", "in_movement"])
    StockTransfer.objects.filter(pk=transfer.pk).update(status=DocStatus.POSTED)
    transfer.status = DocStatus.POSTED
    log_activity(
        actor=actor,
        action=Action.STOCK_TRANSFER,
        entity=transfer,
        changes={
            "status": ["", DocStatus.POSTED],
            "route": ["", f"{transfer.from_warehouse.code} → {transfer.to_warehouse.code}"],
        },
        request=request,
    )


def _lock_pending(model, document):
    document = model.objects.select_for_update().get(pk=document.pk)
    if document.status != DocStatus.PENDING:
        raise BusinessRuleError(f"{document} is {document.get_status_display().lower()} already.")
    return document


@transaction.atomic
def approve_transfer(*, actor, transfer: StockTransfer, request=None) -> StockTransfer:
    transfer = _lock_pending(StockTransfer, transfer)
    lines = [{"product": line.product, "quantity": line.quantity} for line in transfer.lines.select_related("product")]
    ensure_can_approve(actor, ApprovalDocument.STOCK_TRANSFER, _lines_value(lines), transfer.created_by_id)
    StockTransfer.objects.filter(pk=transfer.pk).update(decided_by=actor, decided_at=timezone.now())
    transfer.decided_by = actor
    _post_transfer(actor, transfer, request)  # raises InsufficientStockError if stock left meanwhile -> rollback
    return transfer


@transaction.atomic
def reject_transfer(*, actor, transfer: StockTransfer, reason: str, request=None) -> StockTransfer:
    transfer = _lock_pending(StockTransfer, transfer)
    lines = [{"product": line.product, "quantity": line.quantity} for line in transfer.lines.select_related("product")]
    ensure_can_approve(actor, ApprovalDocument.STOCK_TRANSFER, _lines_value(lines), transfer.created_by_id)
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError("Please give a reason for rejecting.")
    StockTransfer.objects.filter(pk=transfer.pk).update(
        status=DocStatus.REJECTED, decided_by=actor, decided_at=timezone.now(), decision_note=reason[:500]
    )
    transfer.refresh_from_db()
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=transfer,
        changes={"status": [DocStatus.PENDING, DocStatus.REJECTED], "reason": ["", reason]},
        request=request,
    )
    return transfer


# --- Damage reports -----------------------------------------------------------------------------------


@transaction.atomic
def report_damage(
    *,
    actor,
    warehouse: Warehouse,
    product: Product,
    quantity: int,
    reason: str,
    note: str,
    damage_date=None,
    request=None,
) -> StockDamage:
    """Record damaged or expired stock. Posted at once (ADJUSTMENT_OUT in that warehouse) unless the
    approval policy requires approval; the default policy does (a Manager approves)."""
    ensure_can(actor, "stock.damage")
    if not (note or "").strip():
        raise BusinessRuleError("Describe what happened.")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= MAX_QUANTITY:
        raise BusinessRuleError(f"Quantity must be a whole number from 1 to {MAX_QUANTITY:,}.")
    _check_available(warehouse, product, quantity)
    damage = StockDamage.objects.create(
        warehouse=warehouse,
        product=product,
        quantity=quantity,
        reason=reason,
        note=note.strip(),
        damage_date=damage_date or timezone.localdate(),
        created_by=actor,
    )
    assign_number(damage, "number", "DMG")
    log_activity(actor=actor, action=Action.CREATE, entity=damage, request=request)
    needed, _ = approval_rule(ApprovalDocument.STOCK_DAMAGE, product.cost_price * quantity)
    if not needed:
        _post_damage(actor, damage, request)
    return damage


def _post_damage(actor, damage: StockDamage, request) -> None:
    movement = apply_movement(
        actor=actor,
        product_id=damage.product_id,
        movement_type=MovementType.ADJUSTMENT_OUT,
        quantity=damage.quantity,
        reason=damage.reason,
        note=f"{damage.number}: {damage.note}",
        warehouse=damage.warehouse,
    )
    StockDamage.objects.filter(pk=damage.pk).update(status=DocStatus.POSTED, movement=movement)
    damage.status, damage.movement = DocStatus.POSTED, movement
    log_activity(
        actor=actor,
        action=Action.STOCK_ADJUST,
        entity=damage,
        changes={"status": ["", DocStatus.POSTED], "movement": ["", f"{movement.reference} {movement.quantity:+d}"]},
        request=request,
    )


@transaction.atomic
def approve_damage(*, actor, damage: StockDamage, request=None) -> StockDamage:
    damage = _lock_pending(StockDamage, damage)
    ensure_can_approve(actor, ApprovalDocument.STOCK_DAMAGE, damage.value, damage.created_by_id)
    StockDamage.objects.filter(pk=damage.pk).update(decided_by=actor, decided_at=timezone.now())
    damage.decided_by = actor
    _post_damage(actor, damage, request)
    return damage


@transaction.atomic
def reject_damage(*, actor, damage: StockDamage, reason: str, request=None) -> StockDamage:
    damage = _lock_pending(StockDamage, damage)
    ensure_can_approve(actor, ApprovalDocument.STOCK_DAMAGE, damage.value, damage.created_by_id)
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError("Please give a reason for rejecting.")
    StockDamage.objects.filter(pk=damage.pk).update(
        status=DocStatus.REJECTED, decided_by=actor, decided_at=timezone.now(), decision_note=reason[:500]
    )
    damage.refresh_from_db()
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=damage,
        changes={"status": [DocStatus.PENDING, DocStatus.REJECTED], "reason": ["", reason]},
        request=request,
    )
    return damage
