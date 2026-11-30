"""Stock movement ledger (doc 02 §3.5).

Every change to stock is one StockMovement row. Rows are never changed or deleted (BR-07):
mistakes are corrected with an opposite adjustment. Product.quantity_on_hand is a stored copy of
the running total, updated in the same transaction as the movement (INV-1, INV-5).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


class MovementType(models.TextChoices):
    RECEIPT = "RECEIPT", "Goods receipt"
    ISSUE = "ISSUE", "Stock issue"
    ADJUSTMENT_IN = "ADJUSTMENT_IN", "Adjustment in"
    ADJUSTMENT_OUT = "ADJUSTMENT_OUT", "Adjustment out"
    TRANSFER_IN = "TRANSFER_IN", "Transfer in"
    TRANSFER_OUT = "TRANSFER_OUT", "Transfer out"


INBOUND_TYPES = (MovementType.RECEIPT, MovementType.ADJUSTMENT_IN, MovementType.TRANSFER_IN)
OUTBOUND_TYPES = (MovementType.ISSUE, MovementType.ADJUSTMENT_OUT, MovementType.TRANSFER_OUT)


# --- Warehouses (week 1 of the structure plan) ------------------------------------------------------


class WarehouseKind(models.TextChoices):
    STORAGE = "STORAGE", "Storage"
    RECEIVING = "RECEIVING", "Receiving area"


class Warehouse(models.Model):
    """A store or warehouse. Stock is kept per warehouse; exactly one active storage warehouse is the
    default (used when a document does not name a warehouse). Receiving areas hold goods until putaway."""

    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")],
        error_messages={"unique": "Another warehouse already uses this code."},
    )
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=WarehouseKind.choices, default=WarehouseKind.STORAGE)
    location = models.CharField(max_length=255, blank=True)
    in_charge = models.ForeignKey(
        "accounts.Employee", null=True, blank=True, on_delete=models.SET_NULL, related_name="warehouses_in_charge"
    )
    is_default = models.BooleanField(
        "Default warehouse", default=False, help_text="Used when a document does not name a warehouse."
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="inventory_warehouse_name_unique_ci",
                violation_error_message="A warehouse with this name already exists.",
            ),
            models.UniqueConstraint(
                fields=["is_default"],
                condition=Q(is_default=True),
                name="inventory_warehouse_one_default",
                violation_error_message="Another warehouse is already the default.",
            ),
            models.CheckConstraint(condition=Q(kind__in=WarehouseKind.values), name="inventory_warehouse_kind_valid"),
        ]

    def __str__(self):
        return f"{self.code} – {self.name}"

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    def clean(self):
        if self.is_default and (self.kind != WarehouseKind.STORAGE or not self.is_active):
            raise ValidationError({"is_default": "The default warehouse must be an active storage warehouse."})


class StockBalance(models.Model):
    """Quantity of one product in one warehouse. Changed only by the inventory services, together with
    the ledger movement (same rule as Product.quantity_on_hand, BR-03)."""

    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="balances")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="balances")
    quantity = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["warehouse__name", "product__sku"]
        constraints = [
            models.UniqueConstraint(fields=["warehouse", "product"], name="inventory_balance_one_per_warehouse"),
            models.CheckConstraint(condition=Q(quantity__gte=0), name="inventory_balance_gte_0"),
        ]

    def __str__(self):
        return f"{self.product.sku} @ {self.warehouse.code}: {self.quantity}"


class Reason(models.TextChoices):
    PURCHASE = "PURCHASE", "Purchase"
    DISPATCH = "DISPATCH", "Dispatch / delivery"
    INTERNAL_USE = "INTERNAL_USE", "Internal use / production"
    COUNT_CORRECTION = "COUNT_CORRECTION", "Stock count correction"
    DAMAGED = "DAMAGED", "Damaged"
    EXPIRED = "EXPIRED", "Expired"
    OPENING_BALANCE = "OPENING_BALANCE", "Opening balance"
    TRANSFER = "TRANSFER", "Transfer between warehouses"
    PUTAWAY = "PUTAWAY", "Putaway from receiving"
    OTHER = "OTHER", "Other (note required)"


# Which reasons are allowed for which movement type.
REASONS_BY_TYPE = {
    MovementType.RECEIPT: (Reason.PURCHASE,),
    MovementType.ISSUE: (Reason.DISPATCH, Reason.INTERNAL_USE, Reason.OTHER),
    MovementType.ADJUSTMENT_IN: (Reason.COUNT_CORRECTION, Reason.OPENING_BALANCE, Reason.OTHER),
    MovementType.ADJUSTMENT_OUT: (Reason.COUNT_CORRECTION, Reason.DAMAGED, Reason.EXPIRED, Reason.OTHER),
    MovementType.TRANSFER_OUT: (Reason.TRANSFER, Reason.PUTAWAY),
    MovementType.TRANSFER_IN: (Reason.TRANSFER, Reason.PUTAWAY),
}


class ImmutableMovementError(Exception):
    """Raised when code tries to change or delete a stock movement."""


CHANGE_REFUSED = "Stock movements cannot be changed. Record an opposite adjustment instead."
DELETE_REFUSED = "Stock movements cannot be deleted. Record an opposite adjustment instead."


class StockMovementQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableMovementError(CHANGE_REFUSED)

    def delete(self):
        raise ImmutableMovementError(DELETE_REFUSED)


class StockMovement(models.Model):
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="movements")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    # Signed: positive for RECEIPT / ADJUSTMENT_IN / TRANSFER_IN, negative for the outbound types.
    quantity = models.IntegerField()
    balance_after = models.IntegerField()  # the product's total stock after this movement
    warehouse_balance_after = models.IntegerField()  # the product's stock in this warehouse after it
    reason = models.CharField(max_length=30, choices=Reason.choices)
    note = models.CharField(max_length=500, blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = StockMovementQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["product", "created_at"]), models.Index(fields=["movement_type"])]
        constraints = [
            models.CheckConstraint(condition=~Q(quantity=0), name="inventory_movement_quantity_not_zero"),
            models.CheckConstraint(condition=Q(balance_after__gte=0), name="inventory_movement_balance_gte_0"),
            models.CheckConstraint(
                condition=Q(warehouse_balance_after__gte=0), name="inventory_movement_wh_balance_gte_0"
            ),
            models.CheckConstraint(
                condition=(
                    Q(movement_type__in=[t.value for t in INBOUND_TYPES], quantity__gt=0)
                    | Q(movement_type__in=[t.value for t in OUTBOUND_TYPES], quantity__lt=0)
                ),
                name="inventory_movement_sign_matches_type",
            ),
        ]

    def __str__(self):
        return f"{self.reference} {self.get_movement_type_display()} {self.quantity:+d}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ImmutableMovementError(CHANGE_REFUSED)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableMovementError(DELETE_REFUSED)

    @property
    def reference(self) -> str:
        return f"SM-{self.pk:06d}" if self.pk else "SM-new"

    @property
    def is_inbound(self) -> bool:
        return self.quantity > 0


# --- Documents: stock transfer / putaway, stock damage (week 1) ------------------------------------


class DocStatus(models.TextChoices):
    PENDING = "PENDING", "Waiting for approval"
    POSTED = "POSTED", "Posted"
    REJECTED = "REJECTED", "Rejected"


class TransferKind(models.TextChoices):
    TRANSFER = "TRANSFER", "Stock transfer"
    PUTAWAY = "PUTAWAY", "Putaway"


class StockTransfer(models.Model):
    """Moves stock from one warehouse to another (TRF-…), or from a receiving area into storage (PUT-…).
    Posting writes a TRANSFER_OUT and a TRANSFER_IN movement per line in one transaction (all or none).
    Needs approval when the approval policy says so; the stock moves only when it is posted."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    kind = models.CharField(max_length=10, choices=TransferKind.choices, default=TransferKind.TRANSFER)
    from_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="transfers_out")
    to_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="transfers_in")
    transfer_date = models.DateField()
    reference = models.CharField(max_length=50, blank=True, help_text="e.g. the GRN number for a putaway")
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=DocStatus.choices, default=DocStatus.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_warehouse=models.F("to_warehouse")), name="inventory_transfer_two_warehouses"
            ),
            models.CheckConstraint(condition=Q(status__in=DocStatus.values), name="inventory_transfer_status_valid"),
            models.CheckConstraint(condition=Q(kind__in=TransferKind.values), name="inventory_transfer_kind_valid"),
        ]

    def __str__(self):
        return self.number or f"{self.get_kind_display()} #{self.pk}"


class StockTransferLine(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    out_movement = models.OneToOneField(
        StockMovement, null=True, blank=True, on_delete=models.PROTECT, related_name="transfer_out_line"
    )
    in_movement = models.OneToOneField(
        StockMovement, null=True, blank=True, on_delete=models.PROTECT, related_name="transfer_in_line"
    )

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["transfer", "product"], name="inventory_transfer_line_product_once"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inventory_transfer_line_qty_gt_0"),
        ]

    def __str__(self):
        return f"{self.product.sku} × {self.quantity}"


class DamageReason(models.TextChoices):
    DAMAGED = "DAMAGED", "Damaged"
    EXPIRED = "EXPIRED", "Expired"


class StockDamage(models.Model):
    """A damage / expiry report (DMG-…). Posted as an ADJUSTMENT_OUT in its warehouse — at once, or
    after approval when the approval policy says so."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="damages")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="damages")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    reason = models.CharField(max_length=10, choices=DamageReason.choices)
    note = models.CharField("What happened", max_length=500)
    damage_date = models.DateField()
    status = models.CharField(max_length=10, choices=DocStatus.choices, default=DocStatus.PENDING)
    movement = models.OneToOneField(
        StockMovement, null=True, blank=True, on_delete=models.PROTECT, related_name="damage_report"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inventory_damage_qty_gt_0"),
            models.CheckConstraint(condition=Q(status__in=DocStatus.values), name="inventory_damage_status_valid"),
            models.CheckConstraint(condition=Q(reason__in=DamageReason.values), name="inventory_damage_reason_valid"),
        ]

    def __str__(self):
        return self.number or f"Damage #{self.pk}"

    @property
    def value(self):
        return self.product.cost_price * self.quantity
