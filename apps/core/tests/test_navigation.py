"""Sidebar navigation: groups by role, the active page, badges, and the rendered sidebar."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Product
from apps.core.navigation import build_nav
from apps.purchasing import services as po


def find(tree, label):
    for group in tree:
        for item in group["items"]:
            if item["label"] == label:
                return group, item
    raise AssertionError(f"menu {label!r} not in sidebar")


def active_items(tree):
    return [item["label"] for group in tree for item in group["items"] if item["active"]]


@pytest.mark.django_db
class TestActivePage:
    @pytest.mark.parametrize(
        "path, expected",
        [
            ("/masters/products/", "Item category"),  # items open from Item category
            ("/masters/products/7/edit/", "Item category"),
            ("/masters/suppliers/3/", "Supplier"),
            ("/accounts/employees/new/", "Users"),
            ("/accounts/employees/5/", "Users"),
            ("/accounts/hr/employees/5/edit/", "HRM Employee Info"),
            ("/accounts/hr/departments/new/", "HRM Employee Info"),
            ("/accounts/directory/", "HRM Employee Info"),
            ("/accounts/permissions/", "Permissions"),
            ("/inventory/", "Stock on hand"),
            ("/inventory/issue/", "Stock on hand"),
            ("/inventory/ledger/", "Stock Ledger inquiry"),
            ("/inventory/requisitions/to-issue/", "Store requisitions"),
            ("/inventory/requisitions/4/issue/", "Store requisitions"),
            ("/procurement/orders/approvals/", "Purchase Order"),
            ("/procurement/orders/12/", "Purchase Order"),
            ("/procurement/receipts/2/", "Goods receive (GRN)"),
            ("/reports/activity/", "Activity log"),
        ],
    )
    def test_exactly_one_menu_is_active(self, admin_emp, path, expected):
        assert active_items(build_nav(admin_emp, path)) == [expected]

    def test_active_group_is_opened(self, admin_emp):
        tree = build_nav(admin_emp, "/inventory/ledger/")
        assert [g["key"] for g in tree if g["active"]] == ["inventory"]

    def test_module_page_marks_its_group_active(self, admin_emp):
        tree = build_nav(admin_emp, "/modules/masters/", active_module="masters")
        assert [g["key"] for g in tree if g["active"]] == ["masters"]
        assert active_items(tree) == []

    def test_dashboard_has_no_active_module(self, admin_emp):
        assert not any(g["active"] for g in build_nav(admin_emp, "/", "dashboard"))


@pytest.mark.django_db
class TestRolesAndBadges:
    def test_anonymous_gets_empty_sidebar(self):
        assert build_nav(AnonymousUser(), "/") == []

    def test_staff_sidebar_has_no_admin_or_approvals(self, staff_emp):
        tree = build_nav(staff_emp, "/")
        labels = [item["label"] for g in tree for item in g["items"]]
        admin_items = [i["label"] for g in tree if g["key"] == "administration" for i in g["items"]]
        assert admin_items == ["Warehouse"]  # planned; no users, HR records, permissions or roles
        assert "Accounting" not in [g["name"] for g in tree]
        # Week 2: store staff take orders and dispatch, but invoices and the sales report stay with Managers.
        sales_items = [i["label"] for g in tree if g["key"] == "sales" for i in g["items"]]
        assert "Sales order - Feed" in sales_items and "Delivery Order" in sales_items
        assert "Sales Invoice" not in sales_items and "Sales report" not in sales_items
        assert "Stock valuation" not in labels  # finance report hidden from staff

    def test_approval_badge_counts_submitted_pos(self, manager_emp, make_employee, make_supplier, make_product):
        staff = make_employee()
        for _ in range(2):
            order = po.create_po(
                actor=staff,
                supplier=make_supplier(),
                order_date=timezone.localdate(),
                lines=[{"product": make_product(), "quantity": 1}],
            )
            po.submit_po(actor=staff, po=order)
        group, item = find(build_nav(manager_emp, "/"), "Purchase Order")
        assert item["badge"] == 2 and item["badge_style"] == "action"
        assert group["badge"] >= 2

    def test_low_stock_badge_is_a_warning_not_added_to_group(self, staff_emp, make_product):
        low = make_product(reorder_level=10)
        Product.objects.filter(pk=low.pk).update(quantity_on_hand=3)
        make_product()  # out of stock (0)
        make_product(is_active=False)  # inactive products are ignored
        group, item = find(build_nav(staff_emp, "/"), "Stock on hand")
        assert item["badge"] == 2 and item["badge_style"] == "warn"
        assert group["badge"] == 0  # warnings do not count as "work waiting"

    def test_planned_menus_are_greyed_out_not_links(self, admin_emp, planned_menu):
        tree = build_nav(admin_emp, "/transport/")
        transport = next(g for g in tree if g["key"] == "transportation")
        planned = [i for i in transport["items"] if i["soon"]]
        assert [i["label"] for i in planned] == [planned_menu.label]
        assert planned[0]["url"] is None and not planned[0]["active"]
        assert all(i["url"] for i in transport["items"] if not i["soon"])

    def test_planned_menus_render_as_soon_in_the_sidebar(self, client_for, admin_emp, planned_menu):
        html = client_for(admin_emp).get(reverse("core:dashboard")).content.decode()
        assert 'class="nav-item-link is-soon"' in html and ">Soon<" in html

    def test_groups_carry_their_sidebar_section(self, admin_emp):
        tree = build_nav(admin_emp, "/")
        assert {g["key"]: g["section"] for g in tree}["administration"] == "People"
        assert {g["key"]: g["section"] for g in tree}["inventory"] == "Operations"

    def test_sidebar_uses_a_fixed_number_of_queries(self, manager_emp, make_product, django_assert_max_num_queries):
        for _ in range(10):
            make_product()
        with django_assert_max_num_queries(3):
            build_nav(manager_emp, "/")


@pytest.mark.django_db
class TestRenderedSidebar:
    def test_sidebar_has_search_toggle_and_active_link(self, client_for, staff_emp):
        html = client_for(staff_emp).get(reverse("inventory:stock_ledger")).content.decode()
        assert 'id="sidebarSearch"' in html and 'id="sidebarToggle"' in html
        assert 'aria-current="page"' in html
        assert 'id="nav-inventory"' in html

    def test_must_change_password_hides_navigation(self, client_for, make_employee):
        user = make_employee(must_change_password=True)
        html = client_for(user).get(reverse("accounts:password_change")).content.decode()
        assert 'id="sidebarSearch"' not in html and 'id="nav-inventory"' not in html
