"""Warehouses (Administration → Warehouse), built with the simple-master framework."""

from django.db.models import Sum

from apps.accounts.models import WORKING_STATUSES, Employee
from apps.core.crud import Col, Master, register

from .models import Warehouse


@register
class WarehouseMaster(Master):
    key = "warehouse"
    model = Warehouse
    title = "Warehouses"
    noun, noun_plural = "warehouse", "warehouses"
    description = (
        "Stores and warehouses. Stock is kept per warehouse. Goods are received into a receiving area and put "
        "away into storage; the default warehouse is used when a document does not name one."
    )
    icon = "bi-building"
    accent = "slate"
    module_key, module_name = "administration", "Administration"
    view_permission = "warehouse.view"
    manage_permission = "warehouse.manage"
    fields = ("code", "name", "kind", "location", "in_charge", "is_default")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Name"),
        Col("get_kind_display", "Type"),
        Col("location", "Location", wide_only=True),
        Col("in_charge.full_name", "In charge", wide_only=True),
        Col("is_default", "Default", "bool"),
    )
    search_fields = ("code", "name", "location")
    ordering = ("-is_default", "name")
    select_related = ("in_charge",)

    def deactivation_blockers(self, warehouse):
        reasons = []
        if warehouse.is_default:
            reasons.append(f"'{warehouse}' is the default warehouse. Make another warehouse the default first.")
        held = warehouse.balances.aggregate(total=Sum("quantity"))["total"] or 0
        if held:
            reasons.append(f"'{warehouse}' still holds {held:,} units of stock. Transfer it out first.")
        return reasons

    def form_class(self):
        base = super().form_class()

        class WarehouseForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fields["in_charge"].queryset = Employee.objects.filter(status__in=WORKING_STATUSES).order_by(
                    "full_name"
                )
                self.fields["in_charge"].empty_label = "— Nobody —"

            def _get_validation_exclusions(self):
                # "Only one default" is enforced by the database index; save() moves the default from the
                # old warehouse in the same transaction, so the form must not refuse it beforehand.
                excluded = super()._get_validation_exclusions()
                excluded.add("is_default")
                return excluded

            def save(self, commit=True):
                if self.cleaned_data.get("is_default"):
                    Warehouse.objects.filter(is_default=True).exclude(pk=self.instance.pk).update(is_default=False)
                return super().save(commit)

        return WarehouseForm
