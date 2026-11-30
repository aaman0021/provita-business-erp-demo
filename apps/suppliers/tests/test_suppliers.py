"""Supplier screens, services and model rules (FR-SUP-01…04)."""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.audit.models import Action, ActivityLog
from apps.suppliers import services
from apps.suppliers.models import Supplier


def supplier_payload(**overrides):
    data = {
        "code": "sup-100",
        "name": "Test Agro Traders",
        "contact_person": "Rahim",
        "phone": "+880 1711-000000",
        "email": "Sales@Test.example",
        "address": "",
        "notes": "",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
class TestSupplierModel:
    def test_code_and_email_normalised(self, make_supplier):
        supplier = make_supplier(code=" sup-9 ", email="A@B.COM")
        assert supplier.code == "SUP-9" and supplier.email == "a@b.com"

    def test_name_unique_ignoring_case(self, make_supplier, owner):
        make_supplier(name="Delta Grain")
        with pytest.raises(ValidationError):
            Supplier(code="X-1", name="DELTA GRAIN", created_by=owner).full_clean()

    @pytest.mark.parametrize(
        "phone, valid", [("+880 1711-000000", True), ("(02) 555 1234", True), ("12345", False), ("call me", False)]
    )
    def test_phone_format(self, owner, phone, valid):
        supplier = Supplier(code="P-1", name=f"Phone {phone}", phone=phone, created_by=owner)
        if valid:
            supplier.full_clean()
        else:
            with pytest.raises(ValidationError):
                supplier.full_clean()

    def test_suggest_next_code(self, make_supplier):
        make_supplier(code="SUP-004")
        make_supplier(code="SUP-010")
        make_supplier(code="ABC-999")
        assert services.suggest_next_supplier_code() == "SUP-011"

    def test_suggest_first_code(self, db):
        assert services.suggest_next_supplier_code() == "SUP-001"


@pytest.mark.django_db
class TestSupplierScreens:
    @pytest.mark.smoke
    def test_manager_creates_supplier(self, client_for, manager_emp):
        response = client_for(manager_emp).post(reverse("suppliers:supplier_create"), supplier_payload())
        supplier = Supplier.objects.get(code="SUP-100")
        assert response.status_code == 302
        assert supplier.email == "sales@test.example" and supplier.created_by == manager_emp
        assert ActivityLog.objects.filter(action=Action.CREATE, entity_type="Supplier").exists()

    def test_create_form_suggests_code(self, client_for, admin_emp):
        html = client_for(admin_emp).get(reverse("suppliers:supplier_create")).content.decode()
        assert 'value="SUP-001"' in html

    def test_invalid_email_rejected(self, client_for, admin_emp):
        response = client_for(admin_emp).post(reverse("suppliers:supplier_create"), supplier_payload(email="nope"))
        assert response.status_code == 200
        assert not Supplier.objects.exists()

    def test_duplicate_code_rejected(self, client_for, admin_emp, make_supplier):
        make_supplier(code="SUP-100")
        response = client_for(admin_emp).post(reverse("suppliers:supplier_create"), supplier_payload())
        assert response.status_code == 200
        assert "already exists" in response.content.decode()

    def test_staff_can_view_but_not_create(self, client_for, staff_emp, make_supplier):
        supplier = make_supplier(name="Visible Supplier")
        client = client_for(staff_emp)
        assert "Visible Supplier" in client.get(reverse("suppliers:supplier_list")).content.decode()
        assert client.get(reverse("suppliers:supplier_detail", args=[supplier.pk])).status_code == 200
        assert client.post(reverse("suppliers:supplier_create"), supplier_payload()).status_code == 403

    def test_update_logs_changes(self, client_for, admin_emp, make_supplier):
        supplier = make_supplier(code="SUP-200", name="Old Name")
        client_for(admin_emp).post(
            reverse("suppliers:supplier_update", args=[supplier.pk]),
            supplier_payload(code="SUP-200", name="New Name"),
        )
        log = ActivityLog.objects.get(action=Action.UPDATE, entity_id=str(supplier.pk))
        assert log.changes["name"] == ["Old Name", "New Name"]

    def test_deactivated_supplier_not_offered_for_products(self, client_for, admin_emp, make_supplier):
        supplier = make_supplier(name="Gone Traders")
        client = client_for(admin_emp)
        client.post(reverse("suppliers:supplier_set_active", args=[supplier.pk]), {"active": "0"})
        supplier.refresh_from_db()
        assert not supplier.is_active
        assert "Gone Traders" not in client.get(reverse("catalog:product_create")).content.decode()

    def test_detail_lists_products_with_this_supplier(self, client_for, staff_emp, make_supplier, make_product):
        supplier = make_supplier()
        make_product(sku="LINKED-1", preferred_supplier=supplier)
        make_product(sku="OTHER-1")
        html = client_for(staff_emp).get(reverse("suppliers:supplier_detail", args=[supplier.pk])).content.decode()
        assert "LINKED-1" in html and "OTHER-1" not in html

    def test_search_and_status_filter(self, client_for, staff_emp, make_supplier):
        make_supplier(code="SUP-301", name="Alpha Feed", contact_person="Karim")
        make_supplier(code="SUP-302", name="Beta Pack", is_active=False)
        client = client_for(staff_emp)
        html = client.get(reverse("suppliers:supplier_list"), {"q": "karim"}).content.decode()
        assert "SUP-301" in html and "SUP-302" not in html
        html = client.get(reverse("suppliers:supplier_list"), {"status": "inactive"}).content.decode()
        assert "SUP-302" in html and "SUP-301" not in html
