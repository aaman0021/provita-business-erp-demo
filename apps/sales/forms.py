"""Sales forms: they check the shape of the input; services.py re-checks every rule."""

from datetime import timedelta
from decimal import Decimal

from django import forms
from django.core.validators import MaxValueValidator
from django.utils import timezone

from apps.accounting.models import Account
from apps.catalog.models import MAX_QUANTITY, Product
from apps.core.forms import BootstrapFormMixin
from apps.inventory.models import Warehouse

from .models import DOC_GROUP, BookingStatus, Customer, InvoiceStatus, SOStatus

DATE = {"type": "date"}


def _date(**kwargs):
    return forms.DateField(widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"), **kwargs)


class ItemChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.sku} – {obj.name} ({obj.unit})"


def active_customers():
    return Customer.objects.filter(is_active=True).order_by("name")


def doc_items():
    return Product.objects.filter(is_active=True, category__item_group__code=DOC_GROUP).order_by("sku")


def feed_items():
    return Product.objects.filter(is_active=True).exclude(category__item_group__code=DOC_GROUP).order_by("sku")


# --- Bookings ---------------------------------------------------------------------------------------------


class BookingForm(BootstrapFormMixin, forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), empty_label="— Choose a customer —")
    product = ItemChoice(label="Chick item", queryset=Product.objects.none(), empty_label="— Chick item —")
    hatch_date = _date()
    quantity = forms.IntegerField(label="Chicks", min_value=1, max_value=MAX_QUANTITY)
    advance = forms.DecimalField(
        label="Advance received (৳)", required=False, min_value=0, max_digits=16, decimal_places=2, initial=0
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = active_customers()
        self.fields["product"].queryset = doc_items()

    def clean_hatch_date(self):
        value = self.cleaned_data["hatch_date"]
        if value < timezone.localdate():
            raise forms.ValidationError("The hatch date cannot be in the past.")
        return value


class DistributionForm(BootstrapFormMixin, forms.Form):
    product = ItemChoice(label="Chick item", queryset=Product.objects.none(), empty_label="— Chick item —")
    hatch_date = _date()
    available = forms.IntegerField(label="Chicks available from this hatch", min_value=1, max_value=MAX_QUANTITY)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = doc_items()


class BookingFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *BookingStatus.choices])


# --- Orders -----------------------------------------------------------------------------------------------


class OrderHeaderForm(BootstrapFormMixin, forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), empty_label="— Choose a customer —")
    order_date = _date()
    warehouse = forms.ModelChoiceField(
        label="Deliver from", queryset=Warehouse.objects.none(), required=False, empty_label="Default warehouse"
    )
    notes = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = active_customers()
        self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True).order_by("name")
        self.initial.setdefault("order_date", timezone.localdate())

    def clean_order_date(self):
        value = self.cleaned_data["order_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The order date cannot be in the future.")
        return value


class OrderLineForm(BootstrapFormMixin, forms.Form):
    product = ItemChoice(queryset=Product.objects.none(), empty_label="— Item —")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = feed_items()
        self.fields["quantity"].widget.attrs.update({"min": "1"})


class BaseOrderLineFormSet(forms.BaseFormSet):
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
                form.add_error("product", "This item is already on the order.")
            seen.add(product)

    def line_data(self):
        return [
            {"product": f.cleaned_data["product"], "quantity": f.cleaned_data["quantity"]}
            for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE")
        ]


OrderLineFormSet = forms.formset_factory(
    OrderLineForm, formset=BaseOrderLineFormSet, extra=0, min_num=1, validate_min=True, can_delete=True
)


class OrderFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *SOStatus.choices])


class DeliveryForm(BootstrapFormMixin, forms.Form):
    delivery_date = _date()
    vehicle_no = forms.CharField(label="Vehicle no.", max_length=30, required=False)
    driver_name = forms.CharField(max_length=100, required=False)
    driver_phone = forms.CharField(max_length=20, required=False)
    remarks = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("delivery_date", timezone.localdate())
        self.order_lines = [line for line in order.lines.select_related("product") if line.outstanding > 0]
        for line in self.order_lines:
            self.fields[f"qty_{line.pk}"] = forms.IntegerField(
                min_value=0,
                max_value=line.outstanding,
                initial=line.outstanding,
                widget=forms.NumberInput(
                    attrs={
                        "class": "form-control text-end",
                        "min": 0,
                        "max": line.outstanding,
                        "aria-label": f"Quantity of {line.product.sku} to deliver",
                    }
                ),
            )

    def rows(self):
        return [(line, self[f"qty_{line.pk}"]) for line in self.order_lines]

    def clean_delivery_date(self):
        value = self.cleaned_data["delivery_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The delivery date cannot be in the future.")
        return value

    def quantities(self):
        return {line.pk: self.cleaned_data.get(f"qty_{line.pk}") or 0 for line in self.order_lines}

    def transport(self):
        return {k: self.cleaned_data[k] for k in ("vehicle_no", "driver_name", "driver_phone", "remarks")}


# --- Invoices and receipts --------------------------------------------------------------------------------


class InvoiceForm(BootstrapFormMixin, forms.Form):
    invoice_date = _date()
    due_date = _date()

    def __init__(self, *args, delivery, **kwargs):
        super().__init__(*args, **kwargs)
        start = max(delivery.delivery_date, timezone.localdate())
        self.initial.setdefault("invoice_date", start)
        self.initial.setdefault("due_date", start + timedelta(days=30))

    def clean(self):
        data = super().clean()
        if data.get("invoice_date") and data.get("due_date") and data["due_date"] < data["invoice_date"]:
            self.add_error("due_date", "The due date cannot be before the invoice date.")
        return data


class InvoiceFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *InvoiceStatus.choices])


class ReceiptForm(BootstrapFormMixin, forms.Form):
    bank_account = forms.ModelChoiceField(
        label="Received into", queryset=Account.objects.none(), empty_label="— Bank or cash account —"
    )
    receipt_date = _date()
    amount = forms.DecimalField(label="Amount (৳)", min_value=Decimal("0.01"), max_digits=16, decimal_places=2)
    reference = forms.CharField(label="Cheque / transfer ref.", max_length=50, required=False)

    def __init__(self, *args, invoice, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bank_account"].queryset = Account.objects.filter(is_bank=True, is_active=True).order_by("code")
        self.fields["amount"].validators.append(MaxValueValidator(invoice.outstanding))
        self.fields["amount"].widget.attrs["max"] = f"{invoice.outstanding}"
        self.initial.setdefault("receipt_date", timezone.localdate())
        self.initial.setdefault("amount", invoice.outstanding)

    def clean_receipt_date(self):
        value = self.cleaned_data["receipt_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The receipt date cannot be in the future.")
        return value
