"""Forms for requisitions, comparative statements, purchase invoices and supplier payments.
Forms check the shape of the input; the rules are re-checked in procurement.py."""

from datetime import timedelta
from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.accounting.models import Account
from apps.catalog.models import MAX_QUANTITY, Product
from apps.core.forms import BootstrapFormMixin
from apps.suppliers.models import Supplier

from .forms import BasePOLineFormSet, ProductLineChoice
from .models import CSStatus, InvoiceStatus, PRStatus

DATE = {"type": "date"}


class PRForm(BootstrapFormMixin, forms.Form):
    department = forms.CharField(max_length=100)
    purpose = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"placeholder": "What is it for?"}))
    needed_by = forms.DateField(required=False, widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"))

    def clean_needed_by(self):
        value = self.cleaned_data["needed_by"]
        if value and value < timezone.localdate():
            raise forms.ValidationError("The date needed cannot be in the past.")
        return value


class PRLineForm(BootstrapFormMixin, forms.Form):
    """Quantities only; prices come from the supplier quotations."""

    product = ProductLineChoice(queryset=Product.objects.none(), empty_label="— Item —")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(is_active=True).order_by("sku")
        self.fields["quantity"].widget.attrs.update({"min": "1"})


PRLineFormSet = forms.formset_factory(
    PRLineForm, formset=BasePOLineFormSet, extra=0, min_num=1, validate_min=True, can_delete=True
)


class PRFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *PRStatus.choices])


class CSFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *CSStatus.choices])


class ReasonInput(forms.Form):
    reason = forms.CharField(max_length=500, required=False)


class QuotationForm(BootstrapFormMixin, forms.Form):
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.none(), empty_label="— Choose a supplier —")
    reference = forms.CharField(label="Quotation no.", max_length=50, required=False)
    delivery_days = forms.IntegerField(label="Delivery (days)", min_value=0, max_value=365, initial=7)

    def __init__(self, *args, statement, **kwargs):
        super().__init__(*args, **kwargs)
        quoted = statement.quotations.values_list("supplier_id", flat=True)
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True).exclude(pk__in=quoted)
        self.pr_lines = list(statement.requisition.lines.select_related("product"))
        for line in self.pr_lines:
            self.fields[f"price_{line.pk}"] = forms.DecimalField(
                label=f"{line.product.sku} – {line.product.name} × {line.quantity}",
                min_value=Decimal("0"),
                max_digits=12,
                decimal_places=2,
                widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            )

    def price_fields(self):
        return [self[f"price_{line.pk}"] for line in self.pr_lines]

    def prices(self) -> dict[int, Decimal]:
        return {line.pk: self.cleaned_data[f"price_{line.pk}"] for line in self.pr_lines}


class InvoiceForm(BootstrapFormMixin, forms.Form):
    supplier_invoice_no = forms.CharField(label="Supplier invoice no.", max_length=50)
    invoice_date = forms.DateField(widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"))
    due_date = forms.DateField(widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"))
    amount = forms.DecimalField(
        label="Invoice total (৳)",
        max_digits=16,
        decimal_places=2,
        min_value=Decimal("0.01"),
        help_text="Must equal the goods received × the order price (three-way match).",
    )

    def __init__(self, *args, receipt, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("invoice_date", timezone.localdate())
        self.initial.setdefault("due_date", timezone.localdate() + timedelta(days=30))

    def clean(self):
        data = super().clean()
        if data.get("invoice_date") and data.get("due_date") and data["due_date"] < data["invoice_date"]:
            self.add_error("due_date", "The due date cannot be before the invoice date.")
        if data.get("invoice_date") and data["invoice_date"] > timezone.localdate():
            self.add_error("invoice_date", "The invoice date cannot be in the future.")
        return data


class InvoiceFilterForm(forms.Form):
    q = forms.CharField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *InvoiceStatus.choices])


class PaymentForm(BootstrapFormMixin, forms.Form):
    bank_account = forms.ModelChoiceField(
        label="Pay from", queryset=Account.objects.none(), empty_label="— Bank or cash account —"
    )
    payment_date = forms.DateField(widget=forms.DateInput(attrs=DATE, format="%Y-%m-%d"))
    reference = forms.CharField(label="Cheque / transfer ref.", max_length=50, required=False)

    def __init__(self, *args, invoices, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bank_account"].queryset = Account.objects.filter(is_bank=True, is_active=True).order_by("code")
        self.initial.setdefault("payment_date", timezone.localdate())
        self.invoices = list(invoices)
        for invoice in self.invoices:
            self.fields[f"pay_{invoice.pk}"] = forms.DecimalField(
                required=False,
                min_value=Decimal("0"),
                max_value=invoice.outstanding,
                max_digits=16,
                decimal_places=2,
                widget=forms.NumberInput(
                    attrs={
                        "class": "form-control text-end",
                        "aria-label": f"Pay now for {invoice}",
                        "step": "0.01",
                        "min": "0",
                        "max": f"{invoice.outstanding}",
                    }
                ),
            )

    def rows(self):
        return [(invoice, self[f"pay_{invoice.pk}"]) for invoice in self.invoices]

    def clean_payment_date(self):
        value = self.cleaned_data["payment_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The payment date cannot be in the future.")
        return value

    def clean(self):
        data = super().clean()
        if not self.errors and not any(data.get(f"pay_{i.pk}") for i in self.invoices):
            raise forms.ValidationError("Enter an amount for at least one invoice.")
        return data

    def allocations(self) -> dict[int, Decimal]:
        return {i.pk: self.cleaned_data[f"pay_{i.pk}"] for i in self.invoices if self.cleaned_data.get(f"pay_{i.pk}")}
