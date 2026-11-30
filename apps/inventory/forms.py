from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.catalog.models import MAX_QUANTITY, Category, Product, StockStatus
from apps.core.forms import BootstrapFormMixin

from .models import REASONS_BY_TYPE, DamageReason, MovementType, Reason, StockBalance, Warehouse, WarehouseKind


def _held(warehouse, product) -> int:
    return (
        StockBalance.objects.filter(warehouse=warehouse, product=product).values_list("quantity", flat=True).first()
        or 0
    )


class WarehouseChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        kind = " (receiving area)" if obj.kind == WarehouseKind.RECEIVING else ""
        return f"{obj.code} – {obj.name}{kind}"


def _warehouse_field(label="Warehouse", kinds=None, required=True):
    queryset = Warehouse.objects.filter(is_active=True)
    if kinds:
        queryset = queryset.filter(kind__in=kinds)
    return WarehouseChoiceField(
        queryset=queryset.order_by("-is_default", "name"),
        label=label,
        required=required,
        empty_label=None if required else "Default warehouse",
    )


def _default_warehouse():
    return Warehouse.objects.filter(is_default=True, is_active=True).first()


class ProductChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        inactive = " · INACTIVE" if not obj.is_active else ""
        return f"{obj.sku} – {obj.name} (on hand: {obj.quantity_on_hand} {obj.unit}){inactive}"


def _quantity_field():
    return forms.IntegerField(
        min_value=1,
        max_value=MAX_QUANTITY,
        widget=forms.NumberInput(attrs={"min": 1, "max": MAX_QUANTITY, "step": 1}),
        help_text="Whole number, 1 to 1,000,000.",
    )


def _reason_choices(movement_types):
    allowed = []
    for movement_type in movement_types:
        for reason in REASONS_BY_TYPE[movement_type]:
            if reason not in allowed:
                allowed.append(reason)
    return [("", "— Choose a reason —")] + [(r.value, r.label) for r in allowed]


class StockIssueForm(BootstrapFormMixin, forms.Form):
    warehouse = _warehouse_field(required=False)
    product = ProductChoiceField(queryset=Product.objects.none(), empty_label="— Choose a product —")
    quantity = _quantity_field()
    reason = forms.ChoiceField(choices=_reason_choices([MovementType.ISSUE]))
    note = forms.CharField(
        required=False,
        max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "e.g. delivery note number, requesting department"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only active products with stock can be issued.
        self.fields["product"].queryset = Product.objects.filter(is_active=True, quantity_on_hand__gt=0).order_by("sku")
        self.fields["warehouse"].initial = _default_warehouse()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("reason") == Reason.OTHER and not (cleaned.get("note") or "").strip():
            self.add_error("note", "Please add a note when the reason is 'Other'.")
        product, quantity = cleaned.get("product"), cleaned.get("quantity")
        warehouse = cleaned.get("warehouse") or _default_warehouse()
        if product and quantity and warehouse and quantity > _held(warehouse, product):
            self.add_error(
                "quantity", f"Only {_held(warehouse, product)} {product.unit} of {product.sku} is in {warehouse.name}."
            )
        return cleaned


class StockAdjustForm(BootstrapFormMixin, forms.Form):
    warehouse = _warehouse_field(required=False)
    product = ProductChoiceField(queryset=Product.objects.none(), empty_label="— Choose a product —")
    direction = forms.ChoiceField(
        choices=[("IN", "Increase stock (adjust in)"), ("OUT", "Decrease stock (adjust out)")],
        widget=forms.RadioSelect,
        initial="IN",
    )
    quantity = _quantity_field()
    reason = forms.ChoiceField(choices=_reason_choices([MovementType.ADJUSTMENT_IN, MovementType.ADJUSTMENT_OUT]))
    note = forms.CharField(
        required=False,
        max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "e.g. stock count sheet number, what was damaged"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Active products, plus inactive ones that still hold stock (they may only be adjusted out).
        self.fields["product"].queryset = Product.objects.filter(
            Q(is_active=True) | Q(quantity_on_hand__gt=0)
        ).order_by("-is_active", "sku")
        self.fields["direction"].widget.attrs["class"] = "form-check-input"
        self.fields["warehouse"].initial = _default_warehouse()

    def clean(self):
        cleaned = super().clean()
        direction, reason = cleaned.get("direction"), cleaned.get("reason")
        movement_type = MovementType.ADJUSTMENT_IN if direction == "IN" else MovementType.ADJUSTMENT_OUT
        if direction and reason and reason not in REASONS_BY_TYPE[movement_type]:
            word = "increase" if direction == "IN" else "decrease"
            self.add_error("reason", f"'{Reason(reason).label}' cannot be used to {word} stock.")
        if reason == Reason.OTHER and not (cleaned.get("note") or "").strip():
            self.add_error("note", "Please add a note when the reason is 'Other'.")
        product, quantity = cleaned.get("product"), cleaned.get("quantity")
        if product and direction == "IN" and not product.is_active:
            self.add_error("product", f"{product.sku} is inactive: stock can only be adjusted out.")
        warehouse = cleaned.get("warehouse") or _default_warehouse()
        if product and quantity and warehouse and direction == "OUT" and quantity > _held(warehouse, product):
            self.add_error(
                "quantity", f"Only {_held(warehouse, product)} {product.unit} of {product.sku} is in {warehouse.name}."
            )
        return cleaned


STATUS_CHOICES = [("", "All statuses"), ("active", "Active"), ("inactive", "Inactive")]


class StockFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    warehouse = forms.ModelChoiceField(required=False, queryset=Warehouse.objects.all(), empty_label="All warehouses")
    category = forms.ModelChoiceField(required=False, queryset=Category.objects.all(), empty_label="All categories")
    stock = forms.ChoiceField(required=False, choices=[("", "Any stock level"), *StockStatus.choices])
    status = forms.ChoiceField(required=False, choices=STATUS_CHOICES, initial="active")


class LedgerFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Product")
    warehouse = forms.ModelChoiceField(required=False, queryset=Warehouse.objects.all(), empty_label="All warehouses")
    movement_type = forms.ChoiceField(required=False, choices=[("", "All types"), *MovementType.choices])
    reason = forms.ChoiceField(required=False, choices=[("", "All reasons"), *Reason.choices])
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned


# --- Week 1: transfers, putaway, damage; warehouse filters ------------------------------------------


class TransferForm(BootstrapFormMixin, forms.Form):
    from_warehouse = _warehouse_field("From")
    to_warehouse = _warehouse_field("To")
    transfer_date = forms.DateField(label="Date", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    reference = forms.CharField(
        required=False, max_length=50, widget=forms.TextInput(attrs={"placeholder": "e.g. GRN number, request slip"})
    )
    note = forms.CharField(required=False, max_length=500)

    def __init__(self, *args, putaway=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("transfer_date", timezone.localdate())
        if putaway:
            self.fields["from_warehouse"] = _warehouse_field("From receiving area", kinds=[WarehouseKind.RECEIVING])
            self.fields["to_warehouse"] = _warehouse_field("Into storage", kinds=[WarehouseKind.STORAGE])
            for name in ("from_warehouse", "to_warehouse"):
                self.fields[name].widget.attrs["class"] = "form-select"
        self.fields["to_warehouse"].initial = _default_warehouse()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("from_warehouse") and cleaned.get("from_warehouse") == cleaned.get("to_warehouse"):
            self.add_error("to_warehouse", "Choose a different warehouse.")
        if cleaned.get("transfer_date") and cleaned["transfer_date"] > timezone.localdate():
            self.add_error("transfer_date", "The date cannot be in the future.")
        return cleaned


class TransferLineForm(BootstrapFormMixin, forms.Form):
    product = ProductChoiceField(queryset=Product.objects.none(), empty_label="— Item —")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY, widget=forms.NumberInput(attrs={"min": 1}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(quantity_on_hand__gt=0).order_by("sku")


class BaseTransferLineFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            product = form.cleaned_data.get("product")
            if product in seen:
                form.add_error("product", "This item is already on the transfer.")
            seen.add(product)

    def line_data(self) -> list[dict]:
        return [
            {"product": f.cleaned_data["product"], "quantity": f.cleaned_data["quantity"]}
            for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE")
        ]


TransferLineFormSet = forms.formset_factory(
    TransferLineForm, formset=BaseTransferLineFormSet, extra=0, min_num=1, validate_min=True, can_delete=True
)


class DamageForm(BootstrapFormMixin, forms.Form):
    warehouse = _warehouse_field()
    product = ProductChoiceField(queryset=Product.objects.none(), empty_label="— Choose an item —")
    quantity = _quantity_field()
    reason = forms.ChoiceField(choices=DamageReason.choices)
    damage_date = forms.DateField(label="Found on", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    note = forms.CharField(label="What happened", max_length=500, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(quantity_on_hand__gt=0).order_by("sku")
        self.fields["warehouse"].initial = _default_warehouse()
        self.initial.setdefault("damage_date", timezone.localdate())

    def clean(self):
        cleaned = super().clean()
        product, quantity, warehouse = cleaned.get("product"), cleaned.get("quantity"), cleaned.get("warehouse")
        if product and quantity and warehouse and quantity > _held(warehouse, product):
            self.add_error(
                "quantity", f"Only {_held(warehouse, product)} {product.unit} of {product.sku} is in {warehouse.name}."
            )
        if cleaned.get("damage_date") and cleaned["damage_date"] > timezone.localdate():
            self.add_error("damage_date", "The date cannot be in the future.")
        return cleaned


class DecisionForm(BootstrapFormMixin, forms.Form):
    reason = forms.CharField(required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
