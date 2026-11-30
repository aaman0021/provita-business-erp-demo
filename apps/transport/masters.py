"""Vehicle types, vehicles (Transport registration) and the transport crew — simple-master framework."""

from django import forms
from django.db.models import Q

from apps.accounts.models import WORKING_STATUSES, Employee
from apps.core.crud import Col, Master, register

from .models import TransportEmployee, Vehicle, VehicleType

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class _TransportMaster(Master):
    accent = "cyan"
    module_key, module_name = "transportation", "Transportation"
    view_permission = "transport.view"
    manage_permission = "transport.manage"


@register
class VehicleTypeMaster(_TransportMaster):
    key = "vehicle_type"
    model = VehicleType
    title = "Vehicle types"
    noun, noun_plural = "vehicle type", "vehicle types"
    description = "Truck, covered van, pickup… with a typical capacity."
    icon = "bi-truck-front"
    fields = ("code", "name", "capacity_kg")
    columns = (Col("code", "Code", "code"), Col("name", "Name"), Col("capacity_kg", "Capacity (kg)", "num"))
    search_fields = ("code", "name")

    def deactivation_blockers(self, obj):
        count = obj.vehicles.filter(is_active=True).count()
        return [f"{count} active vehicle(s) of this type"] if count else []


@register
class VehicleMaster(_TransportMaster):
    key = "vehicle"
    model = Vehicle
    title = "Transport registration"
    noun, noun_plural = "vehicle", "vehicles"
    description = (
        "Company and hired vehicles with the expiry dates of their papers. A vehicle with any paper expired "
        "cannot be scheduled or sent on a trip."
    )
    icon = "bi-card-checklist"
    fields = (
        "registration_no",
        "vehicle_type",
        "ownership",
        "owner_name",
        "capacity_kg",
        "fitness_expiry",
        "tax_token_expiry",
        "insurance_expiry",
        "route_permit_expiry",
    )
    widgets = {f: DATE for f in ("fitness_expiry", "tax_token_expiry", "insurance_expiry", "route_permit_expiry")}
    columns = (
        Col("registration_no", "Registration", "code"),
        Col("vehicle_type.name", "Type"),
        Col("get_ownership_display", "Ownership"),
        Col("capacity_kg", "Capacity (kg)", "num"),
        Col("next_expiry", "Next paper expiry"),
        Col("owner_name", "Owner", wide_only=True),
    )
    search_fields = ("registration_no", "owner_name", "vehicle_type__name")
    ordering = ("registration_no",)
    select_related = ("vehicle_type",)

    def form_class(self):
        base = super().form_class()

        class VehicleForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                current = self.instance.vehicle_type_id if self.instance.pk else None
                self.fields["vehicle_type"].queryset = VehicleType.objects.filter(Q(is_active=True) | Q(pk=current))
                key = self.add_prefix("registration_no")
                if self.is_bound and key in self.data:
                    data = self.data.copy()
                    data[key] = " ".join((data.get(key) or "").split()).upper()
                    self.data = data

        return VehicleForm


@register
class TransportEmployeeMaster(_TransportMaster):
    key = "crew"
    model = TransportEmployee
    title = "Transport employees"
    noun, noun_plural = "crew member", "crew members"
    description = "Drivers and helpers, each an employee record (HRM). Drivers need a valid licence to be booked."
    icon = "bi-person-badge"
    fields = ("employee", "crew_role", "licence_no", "licence_expiry")
    widgets = {"licence_expiry": DATE}
    columns = (
        Col("employee.employee_id", "Employee ID", "code"),
        Col("employee.full_name", "Name"),
        Col("get_crew_role_display", "Role"),
        Col("licence_no", "Licence no.", wide_only=True),
        Col("licence_expiry", "Licence valid until"),
    )
    search_fields = ("employee__full_name", "employee__employee_id", "licence_no")
    ordering = ("employee__full_name",)
    select_related = ("employee",)

    def form_class(self):
        base = super().form_class()

        class CrewForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                people = Employee.objects.filter(status__in=WORKING_STATUSES)
                if self.instance.pk:
                    people = people | Employee.objects.filter(pk=self.instance.employee_id)
                self.fields["employee"].queryset = people.order_by("full_name")

        return CrewForm
