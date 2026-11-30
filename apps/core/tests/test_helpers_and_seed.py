"""Shared helpers (money filter, sorting) and the demo-data command."""

from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory

from apps.accounts.models import User
from apps.catalog.models import Category, Product
from apps.core.listing import apply_sort
from apps.core.templatetags.erp_tags import money
from apps.suppliers.models import Supplier


@pytest.mark.parametrize(
    "value, expected",
    [(Decimal("1234.5"), "৳ 1,234.50"), (0, "৳ 0.00"), (None, "—"), ("", "—"), ("abc", "—")],
)
def test_money_filter(value, expected):
    assert money(value) == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sort, expected_key",
    [("name", "name"), ("-name", "-name"), ("password", "sku"), ("", "sku"), ("--name", "sku")],
)
def test_apply_sort_allow_list(sort, expected_key):
    request = RequestFactory().get("/", {"sort": sort})
    _, key = apply_sort(request, Product.objects.all(), {"sku": "sku", "name": "name"}, "sku")
    assert key == expected_key


@pytest.mark.django_db
class TestSeedDemo:
    def test_seed_is_fictional_and_idempotent(self, admin_emp, settings):
        settings.DEBUG = True
        call_command("seed_demo")
        counts = (User.objects.count(), Category.objects.count(), Supplier.objects.count(), Product.objects.count())
        call_command("seed_demo")
        assert counts == (
            User.objects.count(),
            Category.objects.count(),
            Supplier.objects.count(),
            Product.objects.count(),
        )
        assert Product.objects.count() >= 10
        assert Product.objects.filter(quantity_on_hand__gt=0).exists()  # opening balances via the ledger
        from apps.inventory.services import check_stock_integrity

        assert check_stock_integrity() == []

    def test_seed_is_complete_whatever_the_administrators_id(self, db, settings):
        """Regression DEF-016: procurement demo data was skipped unless the Administrator was PG-0001."""
        from apps.distribution.models import Trip
        from apps.purchasing.models import PurchaseInvoice, PurchaseRequisition, SupplierPayment
        from apps.sales.models import SalesInvoice

        settings.DEBUG = True
        User.objects.create_superuser(employee_id="BOSS-77", password="some-pass-1", full_name="Any Admin")
        call_command("seed_demo")
        for model in (PurchaseRequisition, PurchaseInvoice, SupplierPayment, SalesInvoice, Trip):
            assert model.objects.exists(), model.__name__

    def test_seed_refuses_without_debug(self, admin_emp, settings):
        settings.DEBUG = False
        with pytest.raises(CommandError):
            call_command("seed_demo")

    def test_seed_needs_an_admin(self, db, settings):
        settings.DEBUG = True
        with pytest.raises(CommandError):
            call_command("seed_demo")
