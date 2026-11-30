"""Sales (week 2): customers, the price chart, DOC bookings, sales orders, delivery orders, sales invoices
and money receipts. Rules live in services.py; the database keeps the hard limits (check constraints)."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q

from apps.catalog.models import MAX_QUANTITY

MONEY = {"max_digits": 16, "decimal_places": 2}
DOC_GROUP = "DOC"  # item group of day-old chicks: sold through bookings, not feed orders


def is_doc(product) -> bool:
    group = getattr(product.category, "item_group", None)
    return bool(group and group.code == DOC_GROUP)


class CustomerType(models.TextChoices):
    DEALER = "DEALER", "Dealer"
    FARMER = "FARMER", "Farmer"
    CORPORATE = "CORPORATE", "Corporate"


class Customer(models.Model):
    """A dealer, farmer or corporate buyer (fictional demo data). Deactivated, never deleted."""

    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")],
        error_messages={"unique": "Another customer already uses this code."},
    )
    name = models.CharField(max_length=150)
    customer_type = models.CharField("Type", max_length=10, choices=CustomerType.choices, default=CustomerType.DEALER)
    phone = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=255, blank=True)
    sales_person = models.ForeignKey(
        "masterdata.SalesPerson", null=True, blank=True, on_delete=models.PROTECT, related_name="customers"
    )
    credit_limit = models.DecimalField(
        "Credit limit (৳)",
        **MONEY,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Unpaid invoices + open orders may not exceed this when an order is approved.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.CheckConstraint(condition=Q(credit_limit__gte=0), name="sales_customer_credit_gte_0")]

    def __str__(self):
        return f"{self.code} – {self.name}"


class SalesPrice(models.Model):
    """One line of the sales price chart: the price of an item from a date on."""

    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="sales_prices")
    price = models.DecimalField(
        "Price (৳)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    effective_from = models.DateField()
    note = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product__sku", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "effective_from"],
                name="sales_price_once_per_date",
                violation_error_message="This item already has a price from that date.",
            ),
            models.CheckConstraint(condition=Q(price__gt=0), name="sales_price_gt_0"),
        ]

    def __str__(self):
        return f"{self.product.sku} {self.price} from {self.effective_from}"


class BookingStatus(models.TextChoices):
    BOOKED = "BOOKED", "Booked"
    CONFIRMED = "CONFIRMED", "Confirmed"  # chicks allocated by the booking distribution
    ORDERED = "ORDERED", "Ordered"
    CANCELLED = "CANCELLED", "Cancelled"


class DocBooking(models.Model):
    """An advance booking of day-old chicks for a hatch date (BK-…)."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="bookings")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    hatch_date = models.DateField()
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    rate = models.DecimalField("Rate per chick (৳)", max_digits=12, decimal_places=2)
    advance = models.DecimalField("Advance received (৳)", **MONEY, default=Decimal("0.00"))
    allocated_quantity = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=BookingStatus.choices, default=BookingStatus.BOOKED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["hatch_date", "created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="sales_booking_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(allocated_quantity__lte=F("quantity")), name="sales_booking_allocated_within_qty"
            ),
            models.CheckConstraint(condition=Q(rate__gt=0) & Q(advance__gte=0), name="sales_booking_money_valid"),
        ]

    def __str__(self):
        return self.number or f"BK #{self.pk}"


class OrderKind(models.TextChoices):
    FEED = "FEED", "Feed"
    DOC = "DOC", "Day-old chicks"


class SOStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    PARTIALLY_DELIVERED = "PARTIALLY_DISPATCHED", "Partially delivered"
    DELIVERED = "DISPATCHED", "Delivered"
    CANCELLED = "CANCELLED", "Cancelled"


OPEN_ORDER_STATUSES = (SOStatus.APPROVED, SOStatus.PARTIALLY_DELIVERED, SOStatus.DELIVERED)
DELIVERABLE_STATUSES = (SOStatus.APPROVED, SOStatus.PARTIALLY_DELIVERED)


class SalesOrder(models.Model):
    """A customer order (SO-…): feed, or day-old chicks from a confirmed booking. Prices come from the
    price chart (feed) or the booking rate (DOC), never typed in."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    kind = models.CharField(max_length=4, choices=OrderKind.choices)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    order_date = models.DateField()
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    booking = models.OneToOneField(
        DocBooking, null=True, blank=True, on_delete=models.PROTECT, related_name="sales_order"
    )
    notes = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=SOStatus.choices, default=SOStatus.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(kind=OrderKind.FEED, booking__isnull=True) | Q(kind=OrderKind.DOC, booking__isnull=False),
                name="sales_order_booking_only_for_doc",
            )
        ]

    def __str__(self):
        return self.number or f"SO #{self.pk}"

    @property
    def total(self) -> Decimal:
        return sum((line.amount for line in self.lines.all()), Decimal("0.00"))


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity_delivered = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="sales_soline_product_once"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="sales_soline_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(quantity_delivered__lte=F("quantity")), name="sales_soline_delivered_within_qty"
            ),
            models.CheckConstraint(condition=Q(unit_price__gt=0), name="sales_soline_price_gt_0"),
        ]

    def __str__(self):
        return f"{self.product.sku} × {self.quantity}"

    @property
    def amount(self) -> Decimal:
        return self.quantity * self.unit_price

    @property
    def outstanding(self) -> int:
        return self.quantity - self.quantity_delivered


class DeliveryStatus(models.TextChoices):
    DISPATCHED = "DISPATCHED", "Dispatched"  # goods have left the warehouse (stock out)
    DELIVERED = "DELIVERED", "Delivered"  # confirmed at the customer (Distribution, week 3)


class DeliveryOrder(models.Model):
    """Goods leaving the warehouse for a sales order (DO-…). Creating it takes the stock out
    (issue, reason Dispatch → Cost of goods sold, D16)."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="deliveries")
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    delivery_date = models.DateField()
    vehicle_no = models.CharField("Vehicle no.", max_length=30, blank=True)
    driver_name = models.CharField(max_length=100, blank=True)
    driver_phone = models.CharField(max_length=20, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=DeliveryStatus.choices, default=DeliveryStatus.DISPATCHED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-delivery_date", "-id"]

    def __str__(self):
        return self.number or f"DO #{self.pk}"

    @property
    def amount(self) -> Decimal:
        return sum((line.amount for line in self.lines.select_related("order_line")), Decimal("0.00"))


class DeliveryLine(models.Model):
    delivery = models.ForeignKey(DeliveryOrder, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name="delivery_lines")
    quantity = models.PositiveIntegerField()
    stock_movement = models.OneToOneField(
        "inventory.StockMovement", on_delete=models.PROTECT, related_name="delivery_line"
    )

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="sales_doline_qty_gt_0")]

    def __str__(self):
        return f"{self.order_line.product.sku} × {self.quantity}"

    @property
    def amount(self) -> Decimal:
        return self.quantity * self.order_line.unit_price


class InvoiceStatus(models.TextChoices):
    UNPAID = "UNPAID", "Unpaid"
    PARTIALLY_PAID = "PARTIALLY_PAID", "Partially paid"
    PAID = "PAID", "Paid"


class SalesInvoice(models.Model):
    """The invoice for one delivery order (INV-…), at the delivered quantities × the order prices.
    Posted at once: Dr Accounts receivable / Cr Sales (feed or DOC)."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="invoices")
    delivery = models.OneToOneField(DeliveryOrder, on_delete=models.PROTECT, related_name="invoice")
    invoice_date = models.DateField()
    due_date = models.DateField()
    amount = models.DecimalField(**MONEY)
    received_amount = models.DecimalField(**MONEY, default=Decimal("0.00"))
    status = models.CharField(max_length=15, choices=InvoiceStatus.choices, default=InvoiceStatus.UNPAID)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-invoice_date", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="sales_invoice_amount_gt_0"),
            models.CheckConstraint(
                condition=Q(received_amount__gte=0) & Q(received_amount__lte=F("amount")),
                name="sales_invoice_received_within_amount",
            ),
            models.CheckConstraint(condition=Q(due_date__gte=F("invoice_date")), name="sales_invoice_due_after_date"),
        ]

    def __str__(self):
        return self.number or f"INV #{self.pk}"

    @property
    def outstanding(self) -> Decimal:
        return self.amount - self.received_amount


class MoneyReceipt(models.Model):
    """Money received from a customer against one invoice (MR-…). Posted at once:
    Dr the bank or cash account / Cr Accounts receivable."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, related_name="receipts")
    receipt_date = models.DateField()
    bank_account = models.ForeignKey("accounting.Account", on_delete=models.PROTECT, related_name="+")
    reference = models.CharField("Cheque / transfer ref.", max_length=50, blank=True)
    amount = models.DecimalField(**MONEY)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-receipt_date", "-id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="sales_receipt_amount_gt_0")]

    def __str__(self):
        return self.number or f"MR #{self.pk}"
