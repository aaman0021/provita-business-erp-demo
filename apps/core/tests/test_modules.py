"""Module registry, launcher dashboard and module landing pages.

The structure is the owner's (2026-11-15, docs/Project_Structure_Plan.md): ten modules in a fixed order,
each with the owner's menus. Planned menus are shown as "Coming soon" (this replaced decision D22).
"""

import pytest
from django.urls import reverse

from apps.accounts.models import Role
from apps.core.modules import MODULES, SECTIONS, all_menus_for, menus_for, modules_for
from apps.core.templatetags.erp_tags import initials

TEN_MODULES = [
    ("administration", "Administration"),
    ("inventory", "Inventory"),
    ("masters", "Master"),
    ("accounting", "Accounting"),
    ("procurement", "Procurement"),
    ("sales", "Sales"),
    ("distribution", "Distribution"),
    ("transportation", "Transportation"),
    ("reports", "Reports"),
    ("support", "IT Support"),
]
BUILT = [key for key, _ in TEN_MODULES]  # week 3: every module of the owner's structure has built menus

# The owner's menus, in order. Two extra built menus are kept on purpose (documented in the plan, §4):
# "Activity log" (Administration) and "Store requisitions" (Inventory).
OWNER_MENUS = {
    "administration": ["Users", "HRM Employee Info", "Permissions", "Roles", "Warehouse", "Approval Policies"],
    "inventory": [
        "Stock on hand",
        "Stock Ledger inquiry",
        "Stock adjustment",
        "Stock putaway",
        "Stock damage",
        "Stock Transfer",
        "Inventory report",
    ],
    "masters": ["Item group", "Item category", "Sales people", "Supplier", "Banks", "Terms & Conditions"],
    "accounting": ["Bank account types", "GL voucher types", "Journal List", "GL voucher", "Charts Of Accounts"],
    "procurement": [
        "Purchase requisition",
        "Comparative Statement",
        "Purchase Order",
        "Goods receive (GRN)",
        "Purchase Invoice",
        "Supplier payments",
        "Procurement Report",
    ],
    "sales": [
        "Customers",  # owner decision 2026-11-17: customers live under Sales
        "Sales price chart",
        "Doc Booking",
        "Booking distribution",
        "Sales order - Feed",
        "Sales order - DOC",
        "Delivery Order",
        "Sales Invoice",
        "Sales report",
    ],
    "distribution": ["Delivery Order", "Distribution Trips", "Distribution report"],
    "transportation": [
        "Transport registration",
        "Vehicle type",
        "Transport employee",
        "Transport Schedule",
        "Vehicle Distribution",
        "Trip bill",
        "Transport expense",
        "Transport rent",
        "Transport report",
    ],
    "reports": [
        "Inventory report",
        "Master report",
        "Account report",
        "Procurement report",
        "Sales report",
        "Distribution report",
        "Transport report",
    ],
}
EXTRA_MENUS = {"administration": ["Activity log"], "inventory": ["Store requisitions"]}


@pytest.mark.django_db
class TestModuleVisibility:
    def test_admin_dashboard_has_the_ten_modules_in_the_owners_order(self, admin_emp):
        assert [(m["key"], m["name"]) for m in modules_for(admin_emp)] == TEN_MODULES

    @pytest.mark.parametrize("key", list(OWNER_MENUS))
    def test_each_module_has_the_owners_menus_in_order(self, key):
        module = next(m for m in MODULES if m.key == key)
        assert [m.label for m in module.menus] == OWNER_MENUS[key] + EXTRA_MENUS.get(key, [])

    def test_modules_with_built_menus_are_marked_built(self, admin_emp):
        built = [m["key"] for m in modules_for(admin_emp) if m["built"]]
        assert sorted(built) == sorted(BUILT)

    @pytest.mark.parametrize(
        "fixture, built, planned",
        [
            ("manager_emp", ["Warehouse", "Activity log"], []),
            ("staff_emp", ["Warehouse"], []),
        ],
    )
    def test_non_admins_get_no_account_or_hr_management(self, request, fixture, built, planned):
        """Users, HRM Employee Info, Permissions and Roles stay restricted (server-side checks too)."""
        user = request.getfixturevalue(fixture)
        administration = next(m for m in MODULES if m.key == "administration")
        assert [m["label"] for m in menus_for(user, administration)] == built
        assert [m["label"] for m in all_menus_for(user, administration) if m["soon"]] == planned

    @pytest.mark.parametrize("role", [Role.HR_OFFICER, Role.EMPLOYEE])
    def test_new_roles_see_only_their_modules(self, make_employee, role):
        keys = [m["key"] for m in modules_for(make_employee(role=role))]
        expected = ["inventory", "support"] if role == Role.EMPLOYEE else ["administration", "inventory", "support"]
        assert keys == expected

    def test_planned_menus_are_shown_but_are_not_links(self, client_for, admin_emp, planned_menu):
        html = client_for(admin_emp).get(reverse("core:module", args=["transportation"])).content.decode()
        assert html.count("Coming soon") == 1 and planned_menu.label in html
        assert 'class="menu-card is-soon"' in html and 'href="None"' not in html

    def test_planned_module_page_is_still_permission_checked(self, client_for, staff_emp):
        assert client_for(staff_emp).get(reverse("core:module", args=["accounting"])).status_code == 403

    def test_unknown_module_is_not_found(self, client_for, admin_emp):
        assert client_for(admin_emp).get(reverse("core:module", args=["no-such-module"])).status_code == 404

    def test_every_module_has_unique_key_known_section_and_menus(self):
        keys = [m.key for m in MODULES]
        assert len(keys) == len(set(keys))
        assert all(m.section in SECTIONS and m.menus for m in MODULES)

    def test_sections_follow_the_module_order_without_repeating(self):
        order = [m.section for m in MODULES]
        collapsed = [s for i, s in enumerate(order) if i == 0 or order[i - 1] != s]
        assert collapsed == [s for s in SECTIONS if s in order]


@pytest.mark.django_db
class TestLauncherDashboard:
    def test_dashboard_shows_only_module_tiles(self, client_for, admin_emp):
        html = client_for(admin_emp).get(reverse("core:dashboard")).content.decode()
        for key in BUILT:
            assert f'data-module="{key}"' in html
            assert reverse("core:module", args=[key]) in html
        assert 'id="moduleSearch"' in html
        # No operational widgets on the launcher (D11)
        for widget in ("kpi-card", "Needs reordering", "Recent stock movements", "waiting for approval", "Stock value"):
            assert widget not in html

    def test_staff_administration_page_offers_no_account_management(self, client_for, staff_emp):
        html = client_for(staff_emp).get(reverse("core:module", args=["administration"])).content.decode()
        for restricted in (
            "accounts:employee_list",
            "accounts:hr_employee_list",
            "accounts:role_list",
            "accounts:permission_list",
        ):
            assert f'href="{reverse(restricted)}"' not in html
        assert "Warehouse" in html  # planned, shown as coming soon

    def test_planned_modules_are_marked_on_the_launcher(self, client_for, admin_emp):
        html = client_for(admin_emp).get(reverse("core:dashboard")).content.decode()
        assert html.count('class="tile-soon"') == 0  # week 3: every module has built menus

    def test_launcher_uses_no_extra_queries_for_data(
        self, client_for, staff_emp, make_product, django_assert_max_num_queries
    ):
        for _ in range(10):
            make_product()
        client = client_for(staff_emp)
        with django_assert_max_num_queries(10):
            client.get(reverse("core:dashboard"))


@pytest.mark.django_db
class TestModuleOverviews:
    def test_inventory_overview_has_stock_figures_and_lists(self, client_for, staff_emp):
        html = client_for(staff_emp).get(reverse("core:module", args=["inventory"])).content.decode()
        assert "Needs reordering" in html and "Recent stock movements" in html and "Store requisitions" in html
        assert "Stock value" not in html  # finance figures hidden from staff

    def test_manager_sees_stock_value(self, client_for, manager_emp):
        html = client_for(manager_emp).get(reverse("core:module", args=["inventory"])).content.decode()
        assert "Stock value" in html

    def test_procurement_overview(self, client_for, manager_emp):
        html = client_for(manager_emp).get(reverse("core:module", args=["procurement"])).content.decode()
        assert "Purchase orders waiting for approval" in html

    def test_masters_and_administration_overviews(self, client_for, admin_emp):
        client = client_for(admin_emp)
        assert "Active products" in client.get(reverse("core:module", args=["masters"])).content.decode()
        assert "Active accounts" in client.get(reverse("core:module", args=["administration"])).content.decode()

    def test_general_employee_sees_only_store_requisitions_in_inventory(self, client_for, make_employee):
        html = (
            client_for(make_employee(role=Role.EMPLOYEE))
            .get(reverse("core:module", args=["inventory"]))
            .content.decode()
        )
        assert f'href="{reverse("requisitions:sr_list")}"' in html
        for restricted in ("inventory:stock_levels", "inventory:stock_ledger", "inventory:stock_adjust"):
            assert f'href="{reverse(restricted)}"' not in html


@pytest.mark.parametrize(
    "name, expected",
    [("Rahim Uddin", "RU"), ("Alice", "A"), ("  sami  ahmed  khan ", "SK"), ("", "?"), (None, "?")],
)
def test_initials(name, expected):
    assert initials(name) == expected
