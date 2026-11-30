from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.accounting.models import Account
from apps.core.forms import BootstrapFormMixin

from .models import CrewRole, ExpenseCategory, Ownership, TransportEmployee, Vehicle


def _date(**kwargs):
    return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), **kwargs)


def _bank_accounts():
    return Account.objects.filter(is_bank=True, is_active=True).order_by("code")


class ScheduleForm(BootstrapFormMixin, forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), empty_label="— Vehicle —")
    driver = forms.ModelChoiceField(queryset=TransportEmployee.objects.none(), required=False, empty_label="No driver")
    start_date = _date()
    end_date = _date()
    purpose = forms.CharField(max_length=200)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.filter(is_active=True).select_related("vehicle_type")
        self.fields["driver"].queryset = TransportEmployee.objects.filter(
            is_active=True, crew_role=CrewRole.DRIVER
        ).select_related("employee")
        today = timezone.localdate()
        self.initial.setdefault("start_date", today)
        self.initial.setdefault("end_date", today)

    def clean(self):
        data = super().clean()
        if data.get("start_date") and data.get("end_date") and data["end_date"] < data["start_date"]:
            self.add_error("end_date", "The end date cannot be before the start date.")
        return data


class ExpenseForm(BootstrapFormMixin, forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), empty_label="— Vehicle —")
    expense_date = _date(label="Date")
    category = forms.ChoiceField(choices=ExpenseCategory.choices)
    amount = forms.DecimalField(label="Amount (৳)", min_value=Decimal("0.01"), max_digits=14, decimal_places=2)
    paid_from = forms.ModelChoiceField(queryset=Account.objects.none(), empty_label="— Bank or cash account —")
    reference = forms.CharField(label="Receipt / memo no.", max_length=50, required=False)
    note = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.order_by("registration_no")
        self.fields["paid_from"].queryset = _bank_accounts()
        self.initial.setdefault("expense_date", timezone.localdate())

    def clean_expense_date(self):
        value = self.cleaned_data["expense_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The date cannot be in the future.")
        return value


class RentForm(BootstrapFormMixin, forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), empty_label="— Hired vehicle —")
    period_from = _date()
    period_to = _date()
    amount = forms.DecimalField(label="Rent (৳)", min_value=Decimal("0.01"), max_digits=14, decimal_places=2)
    paid_from = forms.ModelChoiceField(queryset=Account.objects.none(), empty_label="— Bank or cash account —")
    payment_date = _date()
    reference = forms.CharField(label="Cheque / transfer ref.", max_length=50, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.filter(ownership=Ownership.RENTED).order_by("registration_no")
        self.fields["paid_from"].queryset = _bank_accounts()
        today = timezone.localdate()
        self.initial.setdefault("payment_date", today)
        self.initial.setdefault("period_from", today.replace(day=1))
        self.initial.setdefault("period_to", today)

    def clean(self):
        data = super().clean()
        if data.get("period_from") and data.get("period_to") and data["period_to"] < data["period_from"]:
            self.add_error("period_to", "The period end cannot be before its start.")
        if data.get("payment_date") and data["payment_date"] > timezone.localdate():
            self.add_error("payment_date", "The payment date cannot be in the future.")
        return data
