"""Categories and products (doc 02 §3.2–3.3)."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

MAX_QUANTITY = 1_000_000  # BR-05: upper limit per value, catches typing mistakes

sku_validator = RegexValidator(
    r"^[A-Z0-9][A-Z0-9_-]{1,31}$",
    "SKU must be 2–32 characters: letters, digits, '-' and '_' only.",
)
non_negative_money = [MinValueValidator(Decimal("0.00"))]


class ItemGroup(models.Model):
    """Top level of the item structure (owner's structure, 2026-11-15): Feed, Day-old chicks, Medicine…
    Each item category belongs to one group."""

    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")],
        error_messages={"unique": "Another item group already uses this code."},
    )
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="catalog_itemgroup_name_unique_ci",
                violation_error_message="An item group with this name already exists.",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)


class Category(models.Model):
    item_group = models.ForeignKey(
        ItemGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="categories"
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="catalog_category_name_unique_ci",
                violation_error_message="A category with this name already exists.",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)


class Unit(models.TextChoices):
    PCS = "PCS", "Pieces"
    BOX = "BOX", "Box"
    BAG = "BAG", "Bag"
    PACK = "PACK", "Pack"
    KG = "KG", "Kilogram"
    TON = "TON", "Ton"
    L = "L", "Litre"
    M = "M", "Metre"


class StockStatus(models.TextChoices):
    OK = "OK", "In stock"
    LOW = "LOW", "Low stock"
    OUT = "OUT", "Out of stock"


class ProductQuerySet(models.QuerySet):
    def with_stock_status(self, status: str):
        """Filter by stock status using the BR-17 rules."""
        if status == StockStatus.OUT:
            return self.filter(quantity_on_hand=0)
        low = Q(quantity_on_hand__gt=0, reorder_level__gt=0, quantity_on_hand__lte=F("reorder_level"))
        if status == StockStatus.LOW:
            return self.filter(low)
        if status == StockStatus.OK:
            return self.filter(quantity_on_hand__gt=0).exclude(low)
        return self


class Product(models.Model):
    sku = models.CharField(
        "SKU",
        max_length=32,
        unique=True,
        validators=[sku_validator],
        error_messages={"unique": "A product with this SKU already exists."},
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    preferred_supplier = models.ForeignKey(
        "suppliers.Supplier", null=True, blank=True, on_delete=models.SET_NULL, related_name="preferred_products"
    )
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.PCS)
    cost_price = models.DecimalField(max_digits=12, decimal_places=2, validators=non_negative_money)
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, validators=non_negative_money)
    reorder_level = models.PositiveIntegerField(
        default=0,
        validators=[MaxValueValidator(MAX_QUANTITY)],
        help_text="Stock is 'Low' when the quantity on hand is at or below this level. 0 = never low.",
    )
    # Changed ONLY by the inventory services (BR-03). Never part of a form or API input.
    quantity_on_hand = models.IntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["sku"]
        indexes = [models.Index(fields=["name"]), models.Index(fields=["is_active"])]
        constraints = [
            models.CheckConstraint(condition=Q(cost_price__gte=0), name="catalog_product_cost_price_gte_0"),
            models.CheckConstraint(condition=Q(selling_price__gte=0), name="catalog_product_selling_price_gte_0"),
            models.CheckConstraint(condition=Q(quantity_on_hand__gte=0), name="catalog_product_qty_on_hand_gte_0"),
        ]

    def __str__(self):
        return f"{self.sku} – {self.name}"

    def save(self, *args, **kwargs):
        self.sku = (self.sku or "").strip().upper()
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    @property
    def stock_status(self) -> str:
        if self.quantity_on_hand <= 0:
            return StockStatus.OUT
        if self.reorder_level and self.quantity_on_hand <= self.reorder_level:
            return StockStatus.LOW
        return StockStatus.OK

    @property
    def stock_status_label(self) -> str:
        return StockStatus(self.stock_status).label

    @property
    def is_selling_below_cost(self) -> bool:
        return self.selling_price < self.cost_price

    @property
    def stock_value(self) -> Decimal:
        return self.cost_price * self.quantity_on_hand
