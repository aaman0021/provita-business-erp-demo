"""Product and category screens and services (FR-PRD-01…07)."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.audit.models import Action, ActivityLog
from apps.catalog import services
from apps.catalog.models import Category, Product
from apps.core.exceptions import BusinessRuleError


def product_payload(category, **overrides):
    data = {
        "sku": "rm-test-01",
        "name": "Test Maize",
        "category": category.pk,
        "unit": "KG",
        "cost_price": "32.50",
        "selling_price": "36.00",
        "reorder_level": "100",
        "preferred_supplier": "",
        "description": "",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
class TestCreateProduct:
    @pytest.mark.smoke
    def test_manager_creates_product(self, client_for, manager_emp, make_category):
        category = make_category()
        response = client_for(manager_emp).post(reverse("catalog:product_create"), product_payload(category))
        product = Product.objects.get(sku="RM-TEST-01")
        assert response.status_code == 302
        assert response.url == reverse("catalog:product_detail", args=[product.pk])
        assert product.created_by == manager_emp
        assert product.quantity_on_hand == 0
        assert ActivityLog.objects.filter(action=Action.CREATE, entity_type="Product", actor=manager_emp).exists()

    def test_staff_cannot_create_product(self, client_for, staff_emp, make_category):
        response = client_for(staff_emp).post(reverse("catalog:product_create"), product_payload(make_category()))
        assert response.status_code == 403
        assert not Product.objects.exists()

    def test_quantity_on_hand_cannot_be_posted(self, client_for, admin_emp, make_category):
        """BR-03 / SEC-03: stock only changes through inventory movements."""
        client_for(admin_emp).post(
            reverse("catalog:product_create"),
            product_payload(make_category(), quantity_on_hand="999", is_active="", created_by=""),
        )
        product = Product.objects.get(sku="RM-TEST-01")
        assert product.quantity_on_hand == 0 and product.is_active and product.created_by == admin_emp

    def test_duplicate_sku_rejected_case_insensitively(self, client_for, admin_emp, make_product, make_category):
        make_product(sku="RM-TEST-01")
        response = client_for(admin_emp).post(
            reverse("catalog:product_create"), product_payload(make_category(), sku="rm-test-01")
        )
        assert response.status_code == 200
        assert "already exists" in response.content.decode()

    @pytest.mark.parametrize("field, value", [("cost_price", "-1"), ("selling_price", "abc"), ("reorder_level", "-5")])
    def test_invalid_numbers_rejected(self, client_for, admin_emp, make_category, field, value):
        response = client_for(admin_emp).post(
            reverse("catalog:product_create"), product_payload(make_category(), **{field: value})
        )
        assert response.status_code == 200
        assert not Product.objects.exists()

    def test_inactive_category_not_offered_and_rejected(self, client_for, admin_emp, make_category):
        inactive = make_category(name="Old Stuff", is_active=False)
        client = client_for(admin_emp)
        assert "Old Stuff" not in client.get(reverse("catalog:product_create")).content.decode()
        response = client.post(reverse("catalog:product_create"), product_payload(inactive))
        assert response.status_code == 200
        assert not Product.objects.exists()

    def test_service_rejects_inactive_category_and_supplier(self, admin_emp, make_category, make_supplier):
        """Defence in depth: the service checks even if a form is bypassed."""
        base = {"sku": "X-1", "name": "X", "unit": "PCS", "cost_price": Decimal("1"), "selling_price": Decimal("1")}
        with pytest.raises(BusinessRuleError):
            services.create_product(actor=admin_emp, data={**base, "category": make_category(is_active=False)})
        with pytest.raises(BusinessRuleError):
            services.create_product(
                actor=admin_emp,
                data={**base, "category": make_category(), "preferred_supplier": make_supplier(is_active=False)},
            )

    def test_selling_below_cost_shows_warning(self, client_for, admin_emp, make_category):
        response = client_for(admin_emp).post(
            reverse("catalog:product_create"),
            product_payload(make_category(), cost_price="50.00", selling_price="40.00"),
            follow=True,
        )
        assert "lower than its cost price" in response.content.decode()
        assert Product.objects.filter(sku="RM-TEST-01").exists()  # allowed, only a warning (BR-02)

    def test_xss_in_name_is_escaped(self, client_for, admin_emp, make_category):
        client = client_for(admin_emp)
        client.post(
            reverse("catalog:product_create"), product_payload(make_category(), name="<img src=x onerror=alert(1)>")
        )
        html = client.get(reverse("catalog:product_list")).content.decode()
        assert "<img src=x onerror=alert(1)>" not in html
        assert "&lt;img src=x onerror=alert(1)&gt;" in html


@pytest.mark.django_db
class TestUpdateProduct:
    def test_update_logs_changed_fields(self, client_for, manager_emp, make_product):
        product = make_product(name="Old name")
        payload = product_payload(product.category, sku=product.sku, name="New name")
        client_for(manager_emp).post(reverse("catalog:product_update", args=[product.pk]), payload)
        product.refresh_from_db()
        assert product.name == "New name"
        log = ActivityLog.objects.get(action=Action.UPDATE, entity_id=str(product.pk))
        assert log.changes["name"] == ["Old name", "New name"]

    def test_editing_keeps_current_inactive_category(self, client_for, admin_emp, make_product, make_category):
        """A product whose category was later deactivated can still be edited without changing it."""
        product = make_product(category=make_category(name="Legacy"))
        product.category.is_active = False
        product.category.save()
        payload = product_payload(product.category, sku=product.sku, name="Renamed")
        response = client_for(admin_emp).post(reverse("catalog:product_update", args=[product.pk]), payload)
        assert response.status_code == 302
        product.refresh_from_db()
        assert product.name == "Renamed"

    def test_moving_to_inactive_category_is_blocked(self, admin_emp, make_product, make_category):
        product = make_product()
        with pytest.raises(BusinessRuleError):
            services.update_product(actor=admin_emp, product=product, data={"category": make_category(is_active=False)})

    def test_staff_cannot_edit(self, client_for, staff_emp, make_product):
        product = make_product()
        response = client_for(staff_emp).post(
            reverse("catalog:product_update", args=[product.pk]), product_payload(product.category)
        )
        assert response.status_code == 403


@pytest.mark.django_db
class TestProductStatus:
    def test_deactivate_and_reactivate(self, client_for, manager_emp, make_product):
        product = make_product()
        client = client_for(manager_emp)
        url = reverse("catalog:product_set_active", args=[product.pk])
        client.post(url, {"active": "0"})
        product.refresh_from_db()
        assert not product.is_active
        client.post(url, {"active": "1"})
        product.refresh_from_db()
        assert product.is_active

    def test_reactivation_needs_active_category(self, admin_emp, make_product):
        product = make_product(is_active=False)
        Category.objects.filter(pk=product.category_id).update(is_active=False)
        with pytest.raises(BusinessRuleError, match="category"):
            services.set_product_active(actor=admin_emp, product=product, active=True)


@pytest.mark.django_db
class TestProductList:
    def test_search_filters_and_sort(self, client_for, staff_emp, make_product, make_category):
        feed = make_category(name="Feed")
        make_product(sku="AAA-1", name="Zinc premix", category=feed)
        make_product(sku="BBB-1", name="Bag 50kg")
        client = client_for(staff_emp)
        html = client.get(reverse("catalog:product_list"), {"q": "zinc"}).content.decode()
        assert "AAA-1" in html and "BBB-1" not in html
        html = client.get(reverse("catalog:product_list"), {"category": feed.pk}).content.decode()
        assert "AAA-1" in html and "BBB-1" not in html
        html = client.get(reverse("catalog:product_list"), {"sort": "-sku"}).content.decode()
        assert html.index("BBB-1") < html.index("AAA-1")

    def test_stock_filter(self, client_for, staff_emp, make_product):
        low = make_product(sku="LOW-1", reorder_level=10)
        Product.objects.filter(pk=low.pk).update(quantity_on_hand=5)
        make_product(sku="OUT-1")
        html = client_for(staff_emp).get(reverse("catalog:product_list"), {"stock": "LOW"}).content.decode()
        assert "LOW-1" in html and "OUT-1" not in html

    @pytest.mark.parametrize("sort", ["password", "created_by__password", "-;DROP TABLE", "--sku"])
    def test_unknown_sort_keys_are_ignored(self, client_for, staff_emp, make_product, sort):
        """SEC-10: only allow-listed columns can be sorted."""
        make_product()
        assert client_for(staff_emp).get(reverse("catalog:product_list"), {"sort": sort}).status_code == 200

    @pytest.mark.parametrize("query", ["%", "_", "'", "' OR 1=1 --"])
    def test_special_characters_in_search(self, client_for, staff_emp, query):
        assert client_for(staff_emp).get(reverse("catalog:product_list"), {"q": query}).status_code == 200

    def test_staff_does_not_see_cost_price(self, client_for, staff_emp, manager_emp, make_product):
        product = make_product(cost_price=Decimal("777.77"))
        url = reverse("catalog:product_detail", args=[product.pk])
        assert "777.77" not in client_for(staff_emp).get(url).content.decode()
        assert "777.77" in client_for(manager_emp).get(url).content.decode()

    def test_list_uses_fixed_number_of_queries(
        self, client_for, staff_emp, make_product, django_assert_max_num_queries
    ):
        """NFR-PERF-02: no N+1 queries."""
        for _ in range(15):
            make_product()
        client = client_for(staff_emp)
        with django_assert_max_num_queries(12):
            client.get(reverse("catalog:product_list"))


@pytest.mark.django_db
class TestCategories:
    def test_manager_creates_and_edits_category(self, client_for, manager_emp):
        client = client_for(manager_emp)
        client.post(reverse("catalog:category_create"), {"name": "Feed Additives", "description": ""})
        category = Category.objects.get(name="Feed Additives")
        client.post(reverse("catalog:category_update", args=[category.pk]), {"name": "Additives", "description": "x"})
        category.refresh_from_db()
        assert category.name == "Additives"

    def test_duplicate_category_name_rejected(self, client_for, admin_emp, make_category):
        make_category(name="Packaging")
        response = client_for(admin_emp).post(reverse("catalog:category_create"), {"name": "PACKAGING"})
        assert response.status_code == 200
        assert "already exists" in response.content.decode()

    def test_category_with_active_products_cannot_be_deactivated(self, client_for, admin_emp, make_product):
        """BR-21."""
        product = make_product()
        response = client_for(admin_emp).post(
            reverse("catalog:category_set_active", args=[product.category_id]), {"active": "0"}, follow=True
        )
        assert "still has 1 active product" in response.content.decode()
        assert Category.objects.get(pk=product.category_id).is_active

    def test_empty_category_can_be_deactivated(self, admin_emp, make_category):
        category = make_category()
        services.set_category_active(actor=admin_emp, category=category, active=False)
        category.refresh_from_db()
        assert not category.is_active

    def test_staff_sees_categories_but_cannot_manage(self, client_for, staff_emp, make_category):
        make_category(name="Spare Parts")
        client = client_for(staff_emp)
        html = client.get(reverse("catalog:category_list")).content.decode()
        assert "Spare Parts" in html and reverse("catalog:category_create") not in html
        assert client.post(reverse("catalog:category_create"), {"name": "X"}).status_code == 403
