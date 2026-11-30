"""Inventory pages: stock on hand, issue, adjust, ledger (FR-INV-01…04)."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.catalog.models import Product
from apps.inventory.models import Reason, StockMovement
from apps.inventory.services import adjust_stock


@pytest.fixture
def stocked_product(make_product, owner):
    def _make(qty=50, **extra):
        product = make_product(**extra)
        adjust_stock(actor=owner, product=product, direction="IN", quantity=qty, reason=Reason.OPENING_BALANCE)
        product.refresh_from_db()
        return product

    return _make


@pytest.mark.django_db
class TestIssueScreen:
    @pytest.mark.smoke
    def test_staff_issues_stock(self, client_for, staff_emp, stocked_product):
        product = stocked_product(qty=50)
        response = client_for(staff_emp).post(
            reverse("inventory:stock_issue"),
            {"product": product.pk, "quantity": "12", "reason": Reason.DISPATCH, "note": "DN-4411"},
            follow=True,
        )
        assert "New balance: 38" in response.content.decode()
        product.refresh_from_db()
        assert product.quantity_on_hand == 38

    def test_more_than_on_hand_shows_field_error(self, client_for, staff_emp, stocked_product):
        product = stocked_product(qty=5)
        response = client_for(staff_emp).post(
            reverse("inventory:stock_issue"), {"product": product.pk, "quantity": "6", "reason": Reason.DISPATCH}
        )
        assert response.status_code == 200
        assert "Only 5" in response.content.decode()
        assert Product.objects.get(pk=product.pk).quantity_on_hand == 5

    @pytest.mark.parametrize("quantity", ["0", "-1", "1.5", "abc", "", "1000001"])
    def test_invalid_quantity_values(self, client_for, staff_emp, stocked_product, quantity):
        """EC-07."""
        product = stocked_product()
        response = client_for(staff_emp).post(
            reverse("inventory:stock_issue"), {"product": product.pk, "quantity": quantity, "reason": Reason.DISPATCH}
        )
        assert response.status_code == 200
        assert StockMovement.objects.filter(product=product).count() == 1

    def test_out_of_stock_and_inactive_products_not_offered(self, client_for, staff_emp, make_product, stocked_product):
        make_product(sku="EMPTY-1")
        inactive = stocked_product(sku="GONE-1")
        Product.objects.filter(pk=inactive.pk).update(is_active=False)
        stocked_product(sku="READY-1")
        html = client_for(staff_emp).get(reverse("inventory:stock_issue")).content.decode()
        assert "READY-1" in html and "EMPTY-1" not in html and "GONE-1" not in html

    def test_product_is_preselected_from_link(self, client_for, staff_emp, stocked_product):
        product = stocked_product()
        html = client_for(staff_emp).get(reverse("inventory:stock_issue"), {"product": product.pk}).content.decode()
        assert f'value="{product.pk}" selected' in html

    def test_other_reason_requires_note(self, client_for, staff_emp, stocked_product):
        product = stocked_product()
        response = client_for(staff_emp).post(
            reverse("inventory:stock_issue"), {"product": product.pk, "quantity": "1", "reason": Reason.OTHER}
        )
        assert "Please add a note" in response.content.decode()


@pytest.mark.django_db
class TestAdjustScreen:
    def test_opening_balance(self, client_for, staff_emp, make_product):
        product = make_product()
        client_for(staff_emp).post(
            reverse("inventory:stock_adjust"),
            {"product": product.pk, "direction": "IN", "quantity": "120", "reason": Reason.OPENING_BALANCE},
        )
        assert Product.objects.get(pk=product.pk).quantity_on_hand == 120

    def test_reason_not_matching_direction_shows_error(self, client_for, staff_emp, stocked_product):
        product = stocked_product()
        response = client_for(staff_emp).post(
            reverse("inventory:stock_adjust"),
            {"product": product.pk, "direction": "IN", "quantity": "1", "reason": Reason.DAMAGED},
        )
        assert "cannot be used to increase stock" in response.content.decode()

    def test_inactive_product_with_stock_can_be_cleared(self, client_for, admin_emp, stocked_product):
        product = stocked_product(qty=4)
        Product.objects.filter(pk=product.pk).update(is_active=False)
        client = client_for(admin_emp)
        response = client.post(
            reverse("inventory:stock_adjust"),
            {"product": product.pk, "direction": "IN", "quantity": "1", "reason": Reason.COUNT_CORRECTION},
        )
        assert "can only be adjusted out" in response.content.decode()
        client.post(
            reverse("inventory:stock_adjust"),
            {"product": product.pk, "direction": "OUT", "quantity": "4", "reason": Reason.COUNT_CORRECTION},
        )
        assert Product.objects.get(pk=product.pk).quantity_on_hand == 0


@pytest.mark.django_db
class TestStockLevelsAndLedger:
    def test_stock_levels_default_to_active_products(self, client_for, staff_emp, stocked_product, make_product):
        stocked_product(sku="ACTIVE-1")
        make_product(sku="RETIRED-1", is_active=False)
        client = client_for(staff_emp)
        html = client.get(reverse("inventory:stock_levels")).content.decode()
        assert "ACTIVE-1" in html and "RETIRED-1" not in html
        html = client.get(reverse("inventory:stock_levels"), {"status": "inactive"}).content.decode()
        assert "RETIRED-1" in html and "ACTIVE-1" not in html

    def test_stock_value_only_for_managers(self, client_for, staff_emp, manager_emp, stocked_product):
        stocked_product(qty=3, cost_price=Decimal("1111.11"))
        url = reverse("inventory:stock_levels")
        assert "Stock value" not in client_for(staff_emp).get(url).content.decode()
        html = client_for(manager_emp).get(url).content.decode()
        assert "Stock value" in html and "3,333.33" in html

    def test_ledger_filters(self, client_for, staff_emp, stocked_product):
        a = stocked_product(sku="LEDGER-A")
        stocked_product(sku="LEDGER-B")
        adjust_stock(actor=staff_emp, product=a, direction="OUT", quantity=1, reason=Reason.DAMAGED)
        client = client_for(staff_emp)
        html = client.get(reverse("inventory:stock_ledger"), {"q": "ledger-a"}).content.decode()
        assert "LEDGER-A" in html and "LEDGER-B" not in html
        html = client.get(reverse("inventory:stock_ledger"), {"reason": Reason.DAMAGED}).content.decode()
        assert "LEDGER-A" in html and "LEDGER-B" not in html
        assert "1 movement" in html

    def test_ledger_date_range_validation(self, client_for, staff_emp):
        """EC-24."""
        response = client_for(staff_emp).get(
            reverse("inventory:stock_ledger"), {"date_from": "2026-12-31", "date_to": "2026-01-01"}
        )
        assert "start date must be on or before" in response.content.decode()

    def test_ledger_date_range_includes_today(self, client_for, staff_emp, stocked_product):
        from django.utils import timezone

        stocked_product(sku="TODAY-1")
        today = timezone.localdate().isoformat()
        html = (
            client_for(staff_emp)
            .get(reverse("inventory:stock_ledger"), {"date_from": today, "date_to": today})
            .content.decode()
        )
        assert "TODAY-1" in html

    def test_product_page_shows_movements(self, client_for, staff_emp, stocked_product):
        product = stocked_product(qty=7)
        html = client_for(staff_emp).get(reverse("catalog:product_detail", args=[product.pk])).content.decode()
        assert "Opening balance" in html and "+7" in html

    def test_inventory_overview_shows_reorder_list_and_recent_movements(self, client_for, staff_emp, stocked_product):
        stocked_product(sku="URGENT-1", qty=2, reorder_level=10)
        html = client_for(staff_emp).get(reverse("core:module", args=["inventory"])).content.decode()
        assert "Needs reordering" in html and "URGENT-1" in html and "Recent stock movements" in html

    def test_pages_use_fixed_number_of_queries(
        self, client_for, staff_emp, stocked_product, django_assert_max_num_queries
    ):
        for _ in range(12):
            stocked_product()
        client = client_for(staff_emp)
        # +1 query each since week 1: the warehouse filter's choice list. Still independent of the row count.
        with django_assert_max_num_queries(17):
            client.get(reverse("inventory:stock_levels"))
        with django_assert_max_num_queries(13):
            client.get(reverse("inventory:stock_ledger"))
