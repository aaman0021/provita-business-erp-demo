"""REST API v1: authentication, permissions identical to the web, and business rules through the API."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.audit.models import Action, ActivityLog
from apps.catalog.models import Product
from apps.inventory.models import Reason, StockMovement
from apps.inventory.services import adjust_stock
from apps.purchasing.models import POStatus, PurchaseOrder

TEST_PASSWORD = "Str0ng-Test-Pass!"  # same test-only value as conftest.make_employee


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def api_for(make_employee):
    """An API client authenticated with a real token, like Postman."""

    def _client(user=None, role=Role.STAFF):
        user = user or make_employee(role=role)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=user).key}")
        return client

    return _client


def _token(api, employee_id, password=TEST_PASSWORD):
    return api.post(reverse("api:token"), {"employee_id": employee_id, "password": password}, format="json")


# --- Authentication ---------------------------------------------------------------------------------


@pytest.mark.django_db
class TestAuthentication:
    def test_token_login_and_use(self, api, staff_emp):
        response = _token(api, staff_emp.employee_id.lower())  # Employee IDs are case-insensitive
        assert response.status_code == 200 and response.json()["role"] == Role.STAFF
        api.credentials(HTTP_AUTHORIZATION=f"Token {response.json()['token']}")
        me = api.get(reverse("api:me")).json()
        assert me["employee_id"] == staff_emp.employee_id and "stock.issue" in me["permissions"]
        assert "purchase.approve" not in me["permissions"]

    def test_wrong_password_gives_the_generic_message(self, api, staff_emp):
        response = _token(api, staff_emp.employee_id, "wrong-password")
        assert response.status_code == 401
        assert response.json()["detail"].startswith("Invalid Employee ID or password")
        assert ActivityLog.objects.filter(action=Action.LOGIN_FAILED, actor_employee_id=staff_emp.employee_id).exists()

    def test_lockout_applies_to_the_api_too(self, api, staff_emp):
        for _ in range(5):
            _token(api, staff_emp.employee_id, "wrong-password")
        assert _token(api, staff_emp.employee_id).status_code == 401  # correct password, but locked

    def test_inactive_user_gets_no_token_and_old_tokens_stop_working(self, api, api_for, staff_emp):
        client = api_for(staff_emp)
        staff_emp.is_active = False
        staff_emp.save()
        assert _token(api, staff_emp.employee_id).status_code == 401
        assert client.get(reverse("api:product-list")).status_code == 401

    def test_logout_deletes_the_token(self, api_for, staff_emp):
        client = api_for(staff_emp)
        assert client.delete(reverse("api:logout")).status_code == 204
        assert client.get(reverse("api:me")).status_code == 401

    def test_password_reset_revokes_the_token(self, api_for, admin_emp, staff_emp):
        """SEC-18: an admin password reset ends every API session of that account."""
        from apps.accounts.services import reset_employee_password

        client = api_for(staff_emp)
        reset_employee_password(actor=admin_emp, user=staff_emp, new_password="another-pass-1")
        assert not Token.objects.filter(user=staff_emp).exists()
        assert client.get(reverse("api:me")).status_code == 401

    def test_deactivation_revokes_the_token_for_good(self, api_for, admin_emp, staff_emp):
        from apps.accounts.services import set_employee_active

        client = api_for(staff_emp)
        set_employee_active(actor=admin_emp, user=staff_emp, active=False)
        set_employee_active(actor=admin_emp, user=staff_emp, active=True)
        assert client.get(reverse("api:me")).status_code == 401  # the old token does not come back

    def test_ordinary_saves_keep_the_token(self, api_for, staff_emp):
        client = api_for(staff_emp)
        staff_emp.full_name = "Renamed"
        staff_emp.save()
        assert client.get(reverse("api:me")).status_code == 200

    def test_no_credentials_is_401(self, api):
        assert api.get(reverse("api:product-list")).status_code == 401


# --- Permissions identical to the web -----------------------------------------------------------------


@pytest.mark.django_db
class TestPermissions:
    @pytest.mark.parametrize("role", [Role.HR_OFFICER, Role.EMPLOYEE])
    def test_new_roles_are_denied_business_data(self, api_for, role):
        client = api_for(role=role)
        for name in ("api:product-list", "api:supplier-list", "api:movement-list", "api:po-list"):
            assert client.get(reverse(name)).status_code == 403

    def test_money_fields_hidden_without_finance_permission(self, api_for, make_product):
        make_product(sku="API-1", cost_price=Decimal("9.99"))
        staff_item = api_for(role=Role.STAFF).get(reverse("api:product-list")).json()["results"][0]
        manager_item = api_for(role=Role.MANAGER).get(reverse("api:product-list")).json()["results"][0]
        assert "cost_price" not in staff_item and "stock_value" not in staff_item
        assert manager_item["cost_price"] == "9.99"

    def test_stock_ledger_cannot_be_changed_through_the_api(self, api_for, admin_emp, make_product):
        product = make_product()
        movement = adjust_stock(
            actor=admin_emp, product=product, direction="IN", quantity=5, reason=Reason.OPENING_BALANCE
        )
        client = api_for(role=Role.ADMIN)
        url = reverse("api:movement-detail", args=[movement.pk])
        assert client.put(url, {}, format="json").status_code == 405
        assert client.delete(url).status_code == 405

    def test_product_filters(self, api_for, make_product):
        make_product(sku="FIND-ME")
        make_product(sku="OTHER-1")
        make_product(sku="FIND-OLD", is_active=False)
        client = api_for()
        skus = [p["sku"] for p in client.get(reverse("api:product-list"), {"q": "find"}).json()["results"]]
        assert skus == ["FIND-ME"]
        all_skus = [
            p["sku"] for p in client.get(reverse("api:product-list"), {"q": "find", "active": "all"}).json()["results"]
        ]
        assert sorted(all_skus) == ["FIND-ME", "FIND-OLD"]


# --- Stock ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
class TestStockThroughApi:
    def test_issue_reduces_stock_and_is_logged(self, api_for, admin_emp, staff_emp, make_product):
        product = make_product()
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=10, reason=Reason.OPENING_BALANCE)
        response = api_for(staff_emp).post(
            reverse("api:movement-issue"),
            {"product": product.pk, "quantity": 4, "reason": Reason.INTERNAL_USE},
            format="json",
        )
        assert response.status_code == 201 and response.json()["balance_after"] == 6
        product.refresh_from_db()
        assert product.quantity_on_hand == 6
        assert ActivityLog.objects.filter(action=Action.STOCK_ISSUE, actor=staff_emp).exists()

    def test_cannot_issue_more_than_in_stock(self, api_for, make_product):
        product = make_product()
        response = api_for().post(
            reverse("api:movement-issue"),
            {"product": product.pk, "quantity": 1, "reason": Reason.INTERNAL_USE},
            format="json",
        )
        assert response.status_code == 400 and "detail" in response.json()
        assert not StockMovement.objects.filter(product=product).exists()

    @pytest.mark.parametrize("quantity", [0, -3, "abc"])
    def test_bad_quantities_are_rejected(self, api_for, make_product, quantity):
        response = api_for().post(
            reverse("api:movement-adjust"),
            {"product": make_product().pk, "direction": "IN", "quantity": quantity, "reason": Reason.COUNT_CORRECTION},
            format="json",
        )
        assert response.status_code == 400


# --- Purchase orders -------------------------------------------------------------------------------


@pytest.fixture
def draft_po(api_for, staff_emp, make_supplier, make_product):
    client = api_for(staff_emp)
    response = client.post(
        reverse("api:po-list"),
        {
            "supplier": make_supplier().pk,
            "order_date": timezone.localdate().isoformat(),
            "lines": [{"product": make_product().pk, "quantity": 10, "unit_cost": "5.00"}],
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    return client, response.json()


def _post(client, name, pk, data=None):
    return client.post(reverse(f"api:po-{name}", args=[pk]), data or {}, format="json")


@pytest.mark.django_db
class TestPurchaseOrdersThroughApi:
    def test_full_workflow(self, draft_po, api_for, manager_emp):
        staff, po = draft_po
        assert po["status"] == POStatus.DRAFT and "total" not in po  # staff do not see money
        assert _post(staff, "submit", po["id"]).json()["status"] == POStatus.SUBMITTED
        manager = api_for(manager_emp)
        approved = _post(manager, "approve", po["id"]).json()
        assert approved["status"] == POStatus.APPROVED and approved["total"] == "50.00"
        line = approved["lines"][0]["id"]
        receipt = _post(
            staff,
            "receive",
            po["id"],
            {"received_date": timezone.localdate().isoformat(), "lines": [{"line": line, "quantity": 10}]},
        )
        assert receipt.status_code == 201 and receipt.json()["grn_number"].startswith("GRN-")
        assert PurchaseOrder.objects.get(pk=po["id"]).status == POStatus.RECEIVED
        assert Product.objects.get(pk=approved["lines"][0]["product"]).quantity_on_hand == 10

    def test_staff_cannot_approve(self, draft_po):
        staff, po = draft_po
        _post(staff, "submit", po["id"])
        assert _post(staff, "approve", po["id"]).status_code == 403

    def test_nobody_approves_their_own_order(self, api_for, manager_emp, make_supplier, make_product):
        client = api_for(manager_emp)
        po = client.post(
            reverse("api:po-list"),
            {
                "supplier": make_supplier().pk,
                "order_date": timezone.localdate().isoformat(),
                "lines": [{"product": make_product().pk, "quantity": 1}],
            },
            format="json",
        ).json()
        _post(client, "submit", po["id"])
        assert _post(client, "approve", po["id"]).status_code == 403  # BR-13, through the API too

    def test_reject_needs_a_reason(self, draft_po, api_for, manager_emp):
        staff, po = draft_po
        _post(staff, "submit", po["id"])
        manager = api_for(manager_emp)
        assert _post(manager, "reject", po["id"]).status_code == 400
        assert _post(manager, "reject", po["id"], {"reason": "Too expensive"}).json()["status"] == POStatus.REJECTED

    def test_over_delivery_is_refused_and_nothing_is_received(self, draft_po, api_for, manager_emp):
        staff, po = draft_po
        _post(staff, "submit", po["id"])
        line = _post(api_for(manager_emp), "approve", po["id"]).json()["lines"][0]["id"]
        response = _post(
            staff,
            "receive",
            po["id"],
            {"received_date": timezone.localdate().isoformat(), "lines": [{"line": line, "quantity": 11}]},
        )
        assert response.status_code == 400 and "Over-delivery" in response.json()["detail"]
        assert PurchaseOrder.objects.get(pk=po["id"]).status == POStatus.APPROVED

    def test_duplicate_or_foreign_lines_are_refused(self, draft_po, api_for, manager_emp):
        staff, po = draft_po
        _post(staff, "submit", po["id"])
        line = _post(api_for(manager_emp), "approve", po["id"]).json()["lines"][0]["id"]
        today = timezone.localdate().isoformat()
        duplicate = [{"line": line, "quantity": 1}, {"line": line, "quantity": 1}]
        assert _post(staff, "receive", po["id"], {"received_date": today, "lines": duplicate}).status_code == 400
        foreign = [{"line": line + 9999, "quantity": 1}]
        assert _post(staff, "receive", po["id"], {"received_date": today, "lines": foreign}).status_code == 400

    def test_create_validates_input(self, api_for):
        response = api_for().post(reverse("api:po-list"), {"lines": []}, format="json")
        assert response.status_code == 400 and "supplier" in response.json()
