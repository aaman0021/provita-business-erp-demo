from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.catalog.models import MAX_QUANTITY, Product
from apps.core.forms import BootstrapFormMixin, ReasonForm  # noqa: F401
from apps.inventory.models import Warehouse, WarehouseKind
from apps.suppliers.models import Supplier, phone_validator

from .models import POStatus, PurchaseOrder


class POHeaderForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "order_date", "expected_date", "notes"]
        widgets = {
            "order_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "expected_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"rows": 2, "placeholder": "Delivery terms, payment terms, remarks…"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.supplier_id if self.instance.pk else None
        self.fields["supplier"].queryset = Supplier.objects.filter(Q(is_active=True) | Q(pk=current))
        self.fields["supplier"].empty_label = "— Choose a supplier —"
        if not self.instance.pk:
            self.initial.setdefault("order_date", timezone.localdate())


class ProductLineChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.sku} – {obj.name} ({obj.unit})"


class POLineForm(BootstrapFormMixin, forms.Form):
    product = ProductLineChoice(queryset=Product.objects.none(), empty_label="— Product —")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    unit_cost = forms.DecimalField(
        required=False,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        help_text="Leave empty to use the product's cost price.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(is_active=True).order_by("sku")
        self.fields["unit_cost"].widget.attrs.update({"step": "0.01", "min": "0", "placeholder": "Cost price"})
        self.fields["quantity"].widget.attrs.update({"min": "1"})


class BasePOLineFormSet(forms.BaseFormSet):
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
                form.add_error("product", "This product is already on the order. Use one line per product.")
            seen.add(product)

    def line_data(self) -> list[dict]:
        return [
            {
                "product": f.cleaned_data["product"],
                "quantity": f.cleaned_data["quantity"],
                "unit_cost": f.cleaned_data.get("unit_cost"),
            }
            for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE")
        ]


POLineFormSet = forms.formset_factory(
    POLineForm, formset=BasePOLineFormSet, extra=0, min_num=1, validate_min=True, can_delete=True
)


class ReceiveForm(BootstrapFormMixin, forms.Form):
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="Receive into",
        required=False,  # left empty: the receiving area (or the default warehouse)
        empty_label=None,
        help_text=(
            "Normally the receiving area; put the goods away into storage afterwards (Inventory → Stock putaway)."
        ),
    )
    received_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    delivery_challan_no = forms.CharField(label="Delivery challan no.", max_length=50, required=False)
    vehicle_no = forms.CharField(label="Vehicle no.", max_length=30, required=False)
    driver_name = forms.CharField(max_length=100, required=False)
    driver_phone = forms.CharField(max_length=30, required=False, validators=[phone_validator])
    remarks = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, po=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.po = po
        self.initial.setdefault("received_date", timezone.localdate())
        self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True).order_by("-kind", "name")
        receiving = Warehouse.objects.filter(is_active=True, kind=WarehouseKind.RECEIVING).order_by("name").first()
        self.fields["warehouse"].initial = receiving or Warehouse.objects.filter(is_default=True).first()
        self.line_fields = []
        for line in po.lines.select_related("product"):
            name = f"qty_{line.pk}"
            self.fields[name] = forms.IntegerField(
                min_value=0,
                max_value=line.outstanding,
                initial=line.outstanding,
                required=False,
                widget=forms.NumberInput(attrs={"class": "form-control", "min": 0, "max": line.outstanding}),
            )
            self.line_fields.append((line, name))

    def clean_received_date(self):
        value = self.cleaned_data["received_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The received date cannot be in the future.")
        if value < self.po.order_date:
            raise forms.ValidationError("The received date cannot be before the order date.")
        return value

    def quantities(self) -> dict[int, int]:
        return {line.pk: (self.cleaned_data.get(name) or 0) for line, name in self.line_fields}

    def delivery(self) -> dict:
        keys = ("delivery_challan_no", "vehicle_no", "driver_name", "driver_phone", "remarks")
        return {k: self.cleaned_data.get(k, "") for k in keys}


class POFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *POStatus.choices])
    supplier = forms.ModelChoiceField(required=False, queryset=Supplier.objects.all(), empty_label="All suppliers")
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("date_from") and cleaned.get("date_to") and cleaned["date_from"] > cleaned["date_to"]:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned
