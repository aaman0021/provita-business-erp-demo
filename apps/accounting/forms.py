from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.forms import BootstrapFormMixin

from .models import Account, VoucherStatus, VoucherType


class VoucherForm(BootstrapFormMixin, forms.Form):
    voucher_type = forms.ModelChoiceField(queryset=VoucherType.objects.none(), empty_label=None, label="Voucher type")
    voucher_date = forms.DateField(label="Date", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    narration = forms.CharField(
        max_length=500, widget=forms.TextInput(attrs={"placeholder": "What is this entry for?"})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The system journal is for business documents only.
        self.fields["voucher_type"].queryset = VoucherType.objects.filter(is_active=True).exclude(code="SJ")
        self.initial.setdefault("voucher_date", timezone.localdate())

    def clean_voucher_date(self):
        value = self.cleaned_data["voucher_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The date cannot be in the future.")
        return value


class AccountChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.code} – {obj.name}"


class VoucherLineForm(BootstrapFormMixin, forms.Form):
    account = AccountChoice(queryset=Account.objects.none(), empty_label="— Account —")
    debit = forms.DecimalField(required=False, min_value=Decimal("0"), max_digits=16, decimal_places=2)
    credit = forms.DecimalField(required=False, min_value=Decimal("0"), max_digits=16, decimal_places=2)
    description = forms.CharField(required=False, max_length=255)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Control accounts are posted only by their documents.
        self.fields["account"].queryset = Account.objects.filter(is_active=True, is_control=False).order_by("code")

    def clean(self):
        cleaned = super().clean()
        debit, credit = cleaned.get("debit") or 0, cleaned.get("credit") or 0
        if cleaned.get("account") and (debit > 0) == (credit > 0):
            raise forms.ValidationError("Enter either a debit or a credit.")
        return cleaned


class BaseVoucherLineFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        lines = self.line_data()
        if len(lines) < 2:
            raise forms.ValidationError("A voucher needs at least two lines.")
        debit = sum(line["debit"] for line in lines)
        credit = sum(line["credit"] for line in lines)
        if debit != credit:
            raise forms.ValidationError(f"Debits ({debit:,.2f}) and credits ({credit:,.2f}) must be equal.")

    def line_data(self) -> list[dict]:
        return [
            {
                "account": f.cleaned_data["account"],
                "debit": f.cleaned_data.get("debit") or Decimal("0"),
                "credit": f.cleaned_data.get("credit") or Decimal("0"),
                "description": f.cleaned_data.get("description", ""),
            }
            for f in self.forms
            if f.cleaned_data and f.cleaned_data.get("account") and not f.cleaned_data.get("DELETE")
        ]


VoucherLineFormSet = forms.formset_factory(
    VoucherLineForm, formset=BaseVoucherLineFormSet, extra=0, min_num=2, validate_min=True, can_delete=True
)


class VoucherFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *VoucherStatus.choices])
    voucher_type = forms.ModelChoiceField(required=False, queryset=VoucherType.objects.all(), empty_label="All types")
