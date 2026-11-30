from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.accounting.models import Account
from apps.core.forms import BootstrapFormMixin
from apps.transport.models import CrewRole, TransportEmployee, Vehicle

from .models import TripStatus
from .services import deliveries_free_for_trip


def _date(**kwargs):
    return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), **kwargs)


class DeliveryChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.number} — {obj.sales_order.customer.name} ({obj.delivery_date:%d %b})"


class TripForm(BootstrapFormMixin, forms.Form):
    trip_date = _date()
    route = forms.CharField(
        max_length=200, widget=forms.TextInput(attrs={"placeholder": "e.g. Bogura → Sherpur → Dhunat"})
    )
    deliveries = DeliveryChoice(queryset=None, widget=forms.CheckboxSelectMultiple, label="Delivery orders to carry")
    notes = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["deliveries"].queryset = (
            deliveries_free_for_trip().select_related("sales_order__customer").order_by("delivery_date", "id")
        )
        self.initial.setdefault("trip_date", timezone.localdate())

    def clean_trip_date(self):
        value = self.cleaned_data["trip_date"]
        if value < timezone.localdate():
            raise forms.ValidationError("The trip date cannot be in the past.")
        return value


class AssignForm(BootstrapFormMixin, forms.Form):
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), empty_label="— Vehicle —")
    driver = forms.ModelChoiceField(queryset=TransportEmployee.objects.none(), empty_label="— Driver —")
    helper = forms.ModelChoiceField(queryset=TransportEmployee.objects.none(), required=False, empty_label="No helper")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.filter(is_active=True).select_related("vehicle_type")
        crew = TransportEmployee.objects.filter(is_active=True).select_related("employee")
        self.fields["driver"].queryset = crew.filter(crew_role=CrewRole.DRIVER)
        self.fields["helper"].queryset = crew.filter(crew_role=CrewRole.HELPER)


class CompleteForm(BootstrapFormMixin, forms.Form):
    distance_km = forms.IntegerField(label="Distance driven (km)", min_value=1, max_value=5000)


class TripBillForm(BootstrapFormMixin, forms.Form):
    bill_date = _date()
    rate_per_km = forms.DecimalField(
        label="Rate per km (৳)", min_value=Decimal("0.01"), max_digits=10, decimal_places=2
    )
    other_charges = forms.DecimalField(
        label="Other charges (৳)", min_value=0, max_digits=12, decimal_places=2, required=False, initial=0
    )
    paid_from = forms.ModelChoiceField(queryset=Account.objects.none(), empty_label="— Bank or cash account —")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["paid_from"].queryset = Account.objects.filter(is_bank=True, is_active=True).order_by("code")
        self.initial.setdefault("bill_date", timezone.localdate())


class TripFilterForm(forms.Form):
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *TripStatus.choices])
