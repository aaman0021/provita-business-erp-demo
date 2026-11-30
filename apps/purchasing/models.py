"""Purchase orders and goods receipts (doc 02 §3.6–3.8, workflow WF-6)."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.catalog.models import MAX_QUANTITY


class POStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED", "Partially received"
    RECEIVED = "RECEIVED", "Received"
    CLOSED = "CLOSED", "Closed (short)"
    CANCELLED = "CANCELLED", "Cancelled"


# A PO is "open" while it may still bring goods in. Products and suppliers on an open PO
# cannot be deactivated (BR-09).
OPEN_STATUSES = (POStatus.SUBMITTED, POStatus.APPROVED, POStatus.PARTIALLY_RECEIVED)
RECEIVABLE_STATUSES = (POStatus.APPROVED, POStatus.PARTIALLY_RECEIVED)


class PurchaseOrder(models.Model):
    po_number = models.CharField("PO number", max_length=20, unique=True, null=True, blank=True, editable=False)
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="purchase_orders")
    status = models.CharField(max_length=20, choices=POStatus.choices, default=POStatus.DRAFT)
    order_date = models.DateField()
    expected_date = models.DateField("Expected delivery date", null=True, blank=True)
    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["order_date"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(expected_date__isnull=True) | Q(expected_date__gte=F("order_date")),
                name="purchasing_po_expected_after_order",
                violation_error_message="The expected delivery date cannot be before the order date.",
            ),
            models.CheckConstraint(condition=Q(status__in=POStatus.values), name="purchasing_po_status_valid"),
        ]

    def __str__(self):
        return self.po_number or f"PO (draft #{self.pk})"

    @property
    def total(self) -> Decimal:
        return sum((line.line_total for line in self.lines.all()), Decimal("0.00"))

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES

    @property
    def has_receipts(self) -> bool:
        return self.lines.filter(quantity_received__gt=0).exists()


class PurchaseOrderLine(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="po_lines")
    quantity_ordered = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    quantity_received = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["purchase_order", "product"], name="purchasing_line_product_once"),
            models.CheckConstraint(condition=Q(quantity_ordered__gt=0), name="purchasing_line_qty_gt_0"),
            models.CheckConstraint(condition=Q(unit_cost__gte=0), name="purchasing_line_cost_gte_0"),
            models.CheckConstraint(
                condition=Q(quantity_received__lte=F("quantity_ordered")),
                name="purchasing_line_received_lte_ordered",
            ),
        ]

    def __str__(self):
        return f"{self.product.sku} × {self.quantity_ordered}"

    @property
    def outstanding(self) -> int:
        return self.quantity_ordered - self.quantity_received

    @property
    def line_total(self) -> Decimal:
        return self.unit_cost * self.quantity_ordered


class GoodsReceipt(models.Model):
    """One delivery from the supplier against an approved PO (GRN). Posted to stock when saved."""

    grn_number = models.CharField("GRN number", max_length=20, unique=True, null=True, blank=True, editable=False)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    # Where the goods were received (normally a receiving area; put away into storage afterwards).
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="goods_receipts")
    received_date = models.DateField()
    delivery_challan_no = models.CharField("Delivery challan no.", max_length=50, blank=True)
    vehicle_no = models.CharField("Vehicle no.", max_length=30, blank=True)
    driver_name = models.CharField(max_length=100, blank=True)
    driver_phone = models.CharField(max_length=30, blank=True)
    remarks = models.TextField(blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.grn_number or f"GRN #{self.pk}"

    @property
    def total_quantity(self) -> int:
        return sum(line.quantity for line in self.lines.all())


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    po_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines")
    quantity = models.PositiveIntegerField()
    # The stock movement this receipt line created (RECEIPT, reason PURCHASE).
    stock_movement = models.OneToOneField(
        "inventory.StockMovement", on_delete=models.PROTECT, related_name="receipt_line"
    )

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="purchasing_grn_line_qty_gt_0")]

    def __str__(self):
        return f"{self.po_line.product.sku} × {self.quantity}"

    @property
    def amount(self) -> Decimal:
        """Received quantity at the order price — what the supplier may invoice (three-way match)."""
        return self.quantity * self.po_line.unit_cost


# --- Week 2: purchase requisition, comparative statement, purchase invoice, supplier payment -------


class PRStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    ORDERED = "ORDERED", "Ordered"
    CANCELLED = "CANCELLED", "Cancelled"


class PurchaseRequisition(models.Model):
    """A request to buy (PR-…). Approved requisitions are priced with a comparative statement."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    department = models.CharField(max_length=100)
    purpose = models.CharField(max_length=255)
    needed_by = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=PRStatus.choices, default=PRStatus.DRAFT)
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
            models.CheckConstraint(condition=Q(status__in=PRStatus.values), name="purchasing_pr_status_valid")
        ]

    def __str__(self):
        return self.number or f"PR #{self.pk}"


class PRLine(models.Model):
    requisition = models.ForeignKey(PurchaseRequisition, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["requisition", "product"], name="purchasing_prline_product_once")
        ]

    def __str__(self):
        return f"{self.product.sku} × {self.quantity}"


class CSStatus(models.TextChoices):
    OPEN = "OPEN", "Open"
    DECIDED = "DECIDED", "Decided"


class ComparativeStatement(models.Model):
    """Supplier quotations for one approved requisition, side by side (CS-…)."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    requisition = models.OneToOneField(PurchaseRequisition, on_delete=models.PROTECT, related_name="statement")
    status = models.CharField(max_length=10, choices=CSStatus.choices, default=CSStatus.OPEN)
    chosen = models.ForeignKey("Quotation", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    justification = models.CharField(max_length=500, blank=True)
    purchase_order = models.OneToOneField(
        PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="statement"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number or f"CS #{self.pk}"


class Quotation(models.Model):
    statement = models.ForeignKey(ComparativeStatement, on_delete=models.CASCADE, related_name="quotations")
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="quotations")
    reference = models.CharField("Quotation no.", max_length=50, blank=True)
    delivery_days = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["statement", "supplier"], name="purchasing_quotation_supplier_once")
        ]

    def __str__(self):
        return f"{self.supplier} ({self.reference or 'no ref.'})"

    @property
    def total(self) -> Decimal:
        return sum(
            (ql.unit_price * ql.pr_line.quantity for ql in self.lines.select_related("pr_line")), Decimal("0.00")
        )


class QuotationLine(models.Model):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="lines")
    pr_line = models.ForeignKey(PRLine, on_delete=models.PROTECT, related_name="+")
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["quotation", "pr_line"], name="purchasing_qline_once")]

    def __str__(self):
        return f"{self.pr_line.product.sku} @ {self.unit_price}"


class InvoiceStatus(models.TextChoices):
    UNPAID = "UNPAID", "Unpaid"
    PARTIALLY_PAID = "PARTIALLY_PAID", "Partially paid"
    PAID = "PAID", "Paid"


class PurchaseInvoice(models.Model):
    """The supplier bill for one goods receipt (PI-…), matched to the order price and the received
    quantities (three-way match). Posted at once: Dr Goods received not invoiced / Cr Accounts payable."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="purchase_invoices")
    goods_receipt = models.OneToOneField(GoodsReceipt, on_delete=models.PROTECT, related_name="invoice")
    supplier_invoice_no = models.CharField("Supplier invoice no.", max_length=50)
    invoice_date = models.DateField()
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=15, choices=InvoiceStatus.choices, default=InvoiceStatus.UNPAID)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-invoice_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier", "supplier_invoice_no"],
                name="purchasing_invoice_no_once_per_supplier",
                violation_error_message="This supplier invoice number is already entered.",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="purchasing_invoice_amount_gt_0"),
            models.CheckConstraint(
                condition=Q(paid_amount__gte=0) & Q(paid_amount__lte=F("amount")),
                name="purchasing_invoice_paid_within_amount",
            ),
            models.CheckConstraint(
                condition=Q(due_date__gte=F("invoice_date")), name="purchasing_invoice_due_after_date"
            ),
        ]

    def __str__(self):
        return self.number or f"PI #{self.pk}"

    @property
    def outstanding(self) -> Decimal:
        return self.amount - self.paid_amount


class SupplierPayment(models.Model):
    """A payment to one supplier (SP-…) from a bank or cash account, allocated to that supplier's
    open invoices. Posted at once: Dr Accounts payable / Cr the bank or cash account."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField()
    bank_account = models.ForeignKey("accounting.Account", on_delete=models.PROTECT, related_name="+")
    reference = models.CharField("Cheque / transfer ref.", max_length=50, blank=True)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="purchasing_payment_amount_gt_0")]

    def __str__(self):
        return self.number or f"SP #{self.pk}"


class PaymentAllocation(models.Model):
    payment = models.ForeignKey(SupplierPayment, on_delete=models.CASCADE, related_name="allocations")
    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment", "invoice"], name="purchasing_allocation_once"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="purchasing_allocation_gt_0"),
        ]

    def __str__(self):
        return f"{self.payment} → {self.invoice}: {self.amount}"
