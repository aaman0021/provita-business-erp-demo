"""The simple-master framework (apps/core/crud.py) and the masters built with it in week 1."""

import pytest
from django.urls import reverse

from apps.accounts.models import ApprovalDocument, ApprovalPolicy, Role
from apps.audit.models import Action, ActivityLog
from apps.catalog.models import Category, ItemGroup
from apps.inventory.models import Reason, Warehouse
from apps.masterdata.models import Bank, SalesPerson


@pytest.mark.django_db
class TestFramework:
    def test_create_is_validated_saved_and_logged(self, client_for, manager_emp):
        client = client_for(manager_emp)
        response = client.post(
            reverse("masterdata:bank_create"), {"code": "dbbl-mtj", "name": "Dutch-Bangla Bank", "branch": "Motijheel"}
        )
        assert response.status_code == 302
        bank = Bank.objects.get()
        assert bank.code == "DBBL-MTJ"  # codes are stored in capitals
        assert ActivityLog.objects.filter(action=Action.CREATE, entity_type="Bank", entity_id=str(bank.pk)).exists()

    def test_update_logs_only_the_changes(self, client_for, manager_emp):
        bank = Bank.objects.create(code="AB1", name="AB Bank", branch="Gulshan")
        client_for(manager_emp).post(
            reverse("masterdata:bank_update", args=[bank.pk]), {"code": "AB1", "name": "AB Bank", "branch": "Banani"}
        )
        entry = ActivityLog.objects.get(action=Action.UPDATE, entity_type="Bank")
        assert entry.changes == {"branch": ["Gulshan", "Banani"]}

    def test_validation_errors_come_back_on_the_form(self, client_for, manager_emp):
        Bank.objects.create(code="AB1", name="AB Bank", branch="Gulshan")
        html = (
            client_for(manager_emp)
            .post(
                reverse("masterdata:bank_create"),
                {"code": "AB2", "name": "ab bank", "branch": "GULSHAN", "routing_number": "12AB", "swift_code": "x"},
            )
            .content.decode()
        )
        assert "already registered" in html  # same bank and branch, ignoring letter case
        assert "exactly 9 digits" in html and "8 or 11" in html
        assert Bank.objects.count() == 1

    def test_list_search_and_status_filter(self, client_for, staff_emp):
        Bank.objects.create(code="SBL1", name="Sonali Bank", branch="Bogura")
        Bank.objects.create(code="OLD1", name="Old Bank", branch="Closed", is_active=False)
        client = client_for(staff_emp)
        html = client.get(reverse("masterdata:bank_list"), {"q": "sonali"}).content.decode()
        assert "Sonali Bank" in html and "Old Bank" not in html
        html = client.get(reverse("masterdata:bank_list"), {"status": "inactive"}).content.decode()
        assert "Old Bank" in html and "Sonali Bank" not in html

    def test_view_only_roles_see_no_edit_controls(self, client_for, staff_emp):
        Bank.objects.create(code="SBL1", name="Sonali Bank", branch="Bogura")
        html = client_for(staff_emp).get(reverse("masterdata:bank_list")).content.decode()
        assert "New bank branch" not in html and "row-actions" not in html

    def test_deactivate_and_reactivate_are_logged(self, client_for, manager_emp):
        bank = Bank.objects.create(code="SBL1", name="Sonali Bank", branch="Bogura")
        client = client_for(manager_emp)
        client.post(reverse("masterdata:bank_set_active", args=[bank.pk]), {"active": "0"})
        bank.refresh_from_db()
        assert not bank.is_active
        client.post(reverse("masterdata:bank_set_active", args=[bank.pk]), {"active": "1"})
        bank.refresh_from_db()
        assert bank.is_active
        assert (
            ActivityLog.objects.filter(entity_type="Bank", action__in=[Action.DEACTIVATE, Action.REACTIVATE]).count()
            == 2
        )


@pytest.mark.django_db
class TestWeek1Masters:
    def test_item_group_with_active_categories_cannot_be_deactivated(self, client_for, manager_emp):
        group = ItemGroup.objects.create(code="FEED", name="Feed")
        Category.objects.create(name="Broiler feed", item_group=group)
        client_for(manager_emp).post(reverse("catalog:item_group_set_active", args=[group.pk]), {"active": "0"})
        group.refresh_from_db()
        assert group.is_active

    def test_category_form_offers_the_item_group(self, client_for, manager_emp):
        group = ItemGroup.objects.create(code="FEED", name="Feed")
        client_for(manager_emp).post(reverse("catalog:category_create"), {"name": "Layer feed", "item_group": group.pk})
        assert Category.objects.get(name="Layer feed").item_group == group

    def test_sales_person_must_be_a_working_employee(self, client_for, manager_emp, admin_emp, make_employee):
        from apps.accounts import services as hr

        leaver = make_employee(role=Role.EMPLOYEE)
        hr.change_employment_status(actor=admin_emp, record=leaver.employee_record, status="RESIGNED")
        html = (
            client_for(manager_emp)
            .post(
                reverse("masterdata:sales_person_create"),
                {"employee": leaver.employee_record.pk, "territory": "Rajshahi", "monthly_target": "0"},
            )
            .content.decode()
        )
        assert not SalesPerson.objects.exists() and "Select a valid choice" in html

    def test_warehouse_with_stock_or_default_cannot_be_deactivated(
        self, client_for, manager_emp, admin_emp, make_product
    ):
        from apps.inventory.services import adjust_stock, default_warehouse

        main = default_warehouse()
        store = Warehouse.objects.create(code="WH-B", name="Store B")
        adjust_stock(
            actor=admin_emp,
            product=make_product(),
            direction="IN",
            quantity=3,
            reason=Reason.OPENING_BALANCE,
            warehouse=store,
        )
        client = client_for(manager_emp)
        for warehouse in (main, store):
            client.post(reverse("inventory:warehouse_set_active", args=[warehouse.pk]), {"active": "0"})
            warehouse.refresh_from_db()
            assert warehouse.is_active

    def test_making_another_warehouse_the_default_moves_it(self, client_for, manager_emp):
        from apps.inventory.services import default_warehouse

        old = default_warehouse()
        store = Warehouse.objects.create(code="WH-B", name="Store B")
        response = client_for(manager_emp).post(
            reverse("inventory:warehouse_update", args=[store.pk]),
            {"code": "WH-B", "name": "Store B", "kind": "STORAGE", "is_default": "on"},
        )
        assert response.status_code == 302
        old.refresh_from_db()
        store.refresh_from_db()
        assert store.is_default and not old.is_default

    def test_receiving_area_cannot_be_the_default(self, client_for, manager_emp):
        html = (
            client_for(manager_emp)
            .post(
                reverse("inventory:warehouse_create"),
                {"code": "RCV", "name": "Dock", "kind": "RECEIVING", "is_default": "on"},
            )
            .content.decode()
        )
        assert "must be an active storage warehouse" in html and not Warehouse.objects.filter(code="RCV").exists()

    def test_one_policy_per_document(self, client_for, admin_emp):
        ApprovalPolicy.objects.create(document_type=ApprovalDocument.STOCK_DAMAGE)
        html = (
            client_for(admin_emp)
            .post(
                reverse("masterdata:approval_policy_create"),
                {"document_type": ApprovalDocument.STOCK_DAMAGE, "approver_role": Role.MANAGER, "min_value": "0"},
            )
            .content.decode()
        )
        assert "already has a policy" in html and ApprovalPolicy.objects.count() == 1
