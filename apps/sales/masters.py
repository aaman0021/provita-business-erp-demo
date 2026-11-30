"""Customers and the sales price chart — built with the simple-master framework."""

from django import forms
from django.db.models import Q

from apps.catalog.models import Product
from apps.core.crud import Col, Master, register
from apps.masterdata.models import SalesPerson

from .models import BookingStatus, Customer, SalesPrice, SOStatus

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


@register
class CustomerMaster(Master):
    key = "customer"
    model = Customer
    title = "Customers"
    noun, noun_plural = "customer", "customers"
    description = "Dealers, farmers and corporate buyers, with their sales person and credit limit."
    icon = "bi-people"
    accent = "pink"
    module_key, module_name = "sales", "Sales"
    view_permission = "customer.view"
    manage_permission = "customer.manage"
    fields = ("code", "name", "customer_type", "phone", "address", "sales_person", "credit_limit")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Name"),
        Col("get_customer_type_display", "Type"),
        Col("phone", "Phone", wide_only=True),
        Col("sales_person.employee.full_name", "Sales person", wide_only=True),
        Col("credit_limit", "Credit limit (৳)", "num"),
    )
    search_fields = ("code", "name", "phone", "address")
    ordering = ("name",)
    select_related = ("sales_person__employee",)

    def deactivation_blockers(self, obj):
        open_orders = obj.orders.filter(
            status__in=[SOStatus.SUBMITTED, SOStatus.APPROVED, SOStatus.PARTIALLY_DELIVERED]
        )
        reasons = []
        if open_orders.exists():
            reasons.append(f"{open_orders.count()} open sales order(s)")
        if obj.bookings.filter(status__in=[BookingStatus.BOOKED, BookingStatus.CONFIRMED]).exists():
            reasons.append("open DOC bookings")
        return reasons

    def form_class(self):
        base = super().form_class()

        class CustomerForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                current = self.instance.sales_person_id if self.instance.pk else None
                self.fields["sales_person"].queryset = SalesPerson.objects.filter(
                    Q(is_active=True) | Q(pk=current)
                ).select_related("employee")

        return CustomerForm


@register
class SalesPriceMaster(Master):
    key = "sales_price"
    model = SalesPrice
    title = "Sales price chart"
    noun, noun_plural = "price", "prices"
    description = (
        "The price of each item from a date on. Orders take the price valid on the order date (DOC bookings: "
        "on the hatch date); without one, the item's selling price applies. Prices are never typed on orders."
    )
    icon = "bi-tags-fill"
    accent = "pink"
    module_key, module_name = "sales", "Sales"
    view_permission = "sales.view"
    manage_permission = "sales.price"
    fields = ("product", "price", "effective_from", "note")
    widgets = {"effective_from": DATE}
    columns = (
        Col("product.sku", "Item code", "code"),
        Col("product.name", "Item"),
        Col("effective_from", "From"),
        Col("price", "Price (৳)", "num"),
        Col("note", "Note", wide_only=True),
    )
    search_fields = ("product__sku", "product__name", "note")
    ordering = ("product__sku", "-effective_from")
    select_related = ("product",)

    def form_class(self):
        base = super().form_class()

        class SalesPriceForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                current = self.instance.product_id if self.instance.pk else None
                self.fields["product"].queryset = Product.objects.filter(Q(is_active=True) | Q(pk=current)).order_by(
                    "sku"
                )

        return SalesPriceForm
