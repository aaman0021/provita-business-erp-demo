"""End-to-end journeys (E2E-01 … E2E-12) in a real browser. IDs are used in the traceability matrix
(docs/qa/traceability-matrix.md). Data that is not under test is prepared through the service layer."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from apps.accounting import services as gl
from apps.accounting.models import VoucherStatus, VoucherType
from apps.accounts.models import Role
from apps.distribution.models import TripStatus
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock
from apps.purchasing.models import POStatus, PurchaseOrder
from apps.sales import services as sales
from apps.sales.models import Customer, InvoiceStatus, SalesOrder, SOStatus
from apps.support.models import Ticket, TicketStatus
from apps.transport.models import CrewRole, TransportEmployee, Vehicle, VehicleType

from .conftest import confirm, shot

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def people(make_employee):
    return {
        "admin": make_employee(role=Role.ADMIN, full_name="Ayesha Admin"),
        "manager": make_employee(role=Role.MANAGER, full_name="Monir Manager"),
        "staff": make_employee(role=Role.STAFF, full_name="Sabbir Staff"),
        "employee": make_employee(role=Role.EMPLOYEE, full_name="Emon Employee"),
    }


@pytest.fixture
def stocked(make_product, people):
    def _make(qty=100, **extra):
        product = make_product(**extra)
        adjust_stock(
            actor=people["admin"], product=product, direction="IN", quantity=qty, reason=Reason.OPENING_BALANCE
        )
        product.refresh_from_db()
        return product

    return _make


# --- E2E-01 / 02: login, logout, role visibility ---------------------------------------------------------


def test_e2e_01_login_wrong_password_then_login_and_logout(page, live_server, people):
    staff = people["staff"]
    page.goto(f"{live_server.url}/accounts/login/")
    page.fill("input[name=username]", staff.employee_id.lower())  # IDs are case-insensitive
    page.fill("input[name=password]", "wrong-password")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator("body")).to_contain_text("Invalid Employee ID or password")
    page.fill("input[name=username]", staff.employee_id)
    page.fill("input[name=password]", "Str0ng-Test-Pass!")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator("[data-module=inventory]")).to_be_visible()
    shot(page, "e2e-01-dashboard-staff")
    page.locator("form[action$='/logout/'] button").first.dispatch_event("click")
    page.wait_for_url("**/accounts/login/**")


def test_e2e_02_staff_cannot_reach_accounting_or_admin(as_user, live_server, people):
    page = as_user(people["staff"])
    expect(page.locator("[data-module=accounting]")).to_have_count(0)
    response = page.goto(f"{live_server.url}/accounting/vouchers/")
    assert response.status == 403
    response = page.goto(f"{live_server.url}/accounts/employees/")
    assert response.status in (403, 404)


# --- E2E-03: purchase order → approval → goods receipt -----------------------------------------------------


def test_e2e_03_purchase_order_to_goods_receipt(as_user, live_server, people, make_supplier, make_product):
    supplier, product = make_supplier(), make_product()
    staff = as_user(people["staff"])
    staff.goto(f"{live_server.url}/procurement/orders/new/")
    staff.select_option("#id_supplier", str(supplier.pk))
    staff.select_option("#id_lines-0-product", str(product.pk))
    staff.fill("#id_lines-0-quantity", "40")
    staff.fill("#id_lines-0-unit_cost", "12.50")
    staff.get_by_role("button", name="Save draft").click()
    po = PurchaseOrder.objects.get()
    expect(staff.locator("body")).to_contain_text(po.po_number)
    staff.get_by_role("button", name="Submit for approval").click()
    confirm(staff)

    manager = as_user(people["manager"])
    manager.goto(f"{live_server.url}/procurement/orders/{po.pk}/")
    manager.get_by_role("button", name="Approve").click()
    confirm(manager)
    po.refresh_from_db()
    assert po.status == POStatus.APPROVED

    staff.goto(f"{live_server.url}/procurement/orders/{po.pk}/")
    staff.get_by_role("link", name="Receive goods").click()
    staff.locator("input[name^=qty_]").first.fill("40")
    staff.get_by_role("button", name="Post goods receipt").click()
    if staff.locator("#confirmModalOk").is_visible():
        confirm(staff)
    staff.wait_for_url("**/receipts/**")
    product.refresh_from_db()
    po.refresh_from_db()
    assert product.quantity_on_hand == 40 and po.status == POStatus.RECEIVED
    shot(staff, "e2e-03-goods-receipt")


# --- E2E-04 / 05: feed sale end to end, and the credit limit ------------------------------------------------


def test_e2e_04_feed_order_to_payment(as_user, live_server, people, stocked):
    product = stocked(qty=50)
    customer = Customer.objects.create(code="E2E-C1", name="E2E Dealer", credit_limit=Decimal("100000"))
    staff = as_user(people["staff"])
    staff.goto(f"{live_server.url}/sales/orders/new/")
    staff.select_option("#id_customer", str(customer.pk))
    staff.select_option("#id_lines-0-product", str(product.pk))
    staff.fill("#id_lines-0-quantity", "10")
    staff.get_by_role("button", name="Save draft").click()
    order = SalesOrder.objects.get()
    staff.get_by_role("button", name="Submit for approval").click()
    staff.wait_for_load_state()

    manager = as_user(people["manager"])
    manager.goto(f"{live_server.url}/sales/orders/{order.pk}/")
    expect(manager.locator("body")).to_contain_text("Credit check")
    manager.get_by_role("button", name="Approve").click()
    confirm(manager)

    staff.goto(f"{live_server.url}/sales/orders/{order.pk}/")
    staff.get_by_role("link", name="Create delivery order").click()
    staff.fill("#id_vehicle_no", "DHAKA-TA 11-0001")
    staff.get_by_role("button", name="Dispatch").click()
    staff.wait_for_url("**/deliveries/**")
    product.refresh_from_db()
    assert product.quantity_on_hand == 40

    delivery = order.deliveries.get()
    manager.goto(f"{live_server.url}/sales/deliveries/{delivery.pk}/")
    manager.get_by_role("link", name="Create sales invoice").click()
    manager.get_by_role("button", name="Issue and post").click()
    manager.wait_for_url("**/invoices/**")
    gl.ensure_chart()
    manager.reload()
    manager.select_option("#id_bank_account", str(gl.account(gl.BANK).pk))
    manager.get_by_role("button", name="Record and post").click()
    manager.wait_for_load_state()
    invoice = delivery.invoice
    invoice.refresh_from_db()
    assert invoice.status == InvoiceStatus.PAID and invoice.amount == Decimal("120.00")
    shot(manager, "e2e-04-sales-invoice-paid")


def test_e2e_05_credit_limit_blocks_approval(as_user, live_server, people, stocked):
    product = stocked()
    customer = Customer.objects.create(code="E2E-C2", name="Small Farm", credit_limit=Decimal("50"))
    order = sales.create_feed_order(
        actor=people["staff"],
        customer=customer,
        order_date=timezone.localdate(),
        lines=[{"product": product, "quantity": 10}],
    )
    sales.submit_order(actor=people["staff"], order=order)
    manager = as_user(people["manager"])
    manager.goto(f"{live_server.url}/sales/orders/{order.pk}/")
    expect(manager.locator("body")).to_contain_text("Approval will be refused")
    manager.get_by_role("button", name="Approve").click()
    confirm(manager)
    expect(manager.locator("body")).to_contain_text("Credit limit exceeded")
    order.refresh_from_db()
    assert order.status == SOStatus.SUBMITTED
    shot(manager, "e2e-05-credit-limit")


# --- E2E-06: maker–checker on vouchers ------------------------------------------------------------------------


def test_e2e_06_voucher_maker_cannot_post_checker_can(as_user, live_server, people):
    gl.ensure_chart()
    voucher = gl.create_voucher(
        actor=people["manager"],
        voucher_type=VoucherType.objects.get(code="JV"),
        voucher_date=timezone.localdate(),
        narration="E2E owner capital",
        lines=[
            {"account": gl.account(gl.CASH), "debit": Decimal("500")},
            {"account": gl.account(gl.CAPITAL), "credit": Decimal("500")},
        ],
    )
    maker = as_user(people["manager"])
    maker.goto(f"{live_server.url}/accounting/vouchers/{voucher.pk}/")
    expect(maker.get_by_role("button", name="Post")).to_have_count(0)
    expect(maker.locator("body")).to_contain_text("another person must post it")
    checker = as_user(people["admin"])
    checker.goto(f"{live_server.url}/accounting/vouchers/{voucher.pk}/")
    checker.get_by_role("button", name="Post").click()
    confirm(checker)
    voucher.refresh_from_db()
    assert voucher.status == VoucherStatus.POSTED and voucher.posted_by == people["admin"]
    shot(checker, "e2e-06-voucher-posted")


# --- E2E-07: distribution trip ----------------------------------------------------------------------------------


def test_e2e_07_trip_plan_assign_dispatch_complete(as_user, live_server, people, stocked, make_employee):
    product = stocked()
    customer = Customer.objects.create(code="E2E-C3", name="Trip Dealer", credit_limit=Decimal("100000"))
    order = sales.create_feed_order(
        actor=people["staff"],
        customer=customer,
        order_date=timezone.localdate(),
        lines=[{"product": product, "quantity": 5}],
    )
    sales.submit_order(actor=people["staff"], order=order)
    sales.approve_order(actor=people["manager"], order=order)
    delivery = sales.create_delivery(
        actor=people["staff"], order=order, quantities={order.lines.get().pk: 5}, delivery_date=order.order_date
    )
    until = order.order_date + timedelta(days=300)
    vehicle = Vehicle.objects.create(
        registration_no="E2E-TA 01",
        vehicle_type=VehicleType.objects.create(code="TRK", name="Truck"),
        capacity_kg=5000,
        fitness_expiry=until,
        tax_token_expiry=until,
        insurance_expiry=until,
        route_permit_expiry=until,
    )
    driver = TransportEmployee.objects.create(
        employee=make_employee(role=Role.EMPLOYEE, full_name="Dulal Driver").employee_record,
        crew_role=CrewRole.DRIVER,
        licence_no="DL-1",
        licence_expiry=until,
    )

    staff = as_user(people["staff"])
    staff.goto(f"{live_server.url}/distribution/trips/new/")
    staff.fill("#id_route", "Bogura → Sherpur")
    staff.check(f"input[name=deliveries][value='{delivery.pk}']")
    staff.get_by_role("button", name="Plan trip").click()
    staff.wait_for_url("**/trips/*/")
    trip = delivery.trip_stops.get().trip

    manager = as_user(people["manager"])
    manager.goto(f"{live_server.url}/distribution/vehicles/")
    manager.select_option(f"select[aria-label='Vehicle for {trip.number}']", str(vehicle.pk))
    manager.select_option(f"select[aria-label='Driver for {trip.number}']", str(driver.pk))
    manager.get_by_role("button", name="Assign").click()
    expect(manager.locator("body")).to_contain_text("vehicle and crew assigned")

    staff.goto(f"{live_server.url}/distribution/trips/{trip.pk}/")
    staff.get_by_role("button", name="Dispatch trip").click()
    confirm(staff)
    staff.fill("#id_distance_km", "42")
    staff.get_by_role("button", name="Complete trip").click()
    confirm(staff)
    trip.refresh_from_db()
    delivery.refresh_from_db()
    assert trip.status == TripStatus.COMPLETED and delivery.status == "DELIVERED"
    shot(staff, "e2e-07-trip-completed")


# --- E2E-08: IT ticket ------------------------------------------------------------------------------------------


def test_e2e_08_ticket_raise_resolve_close_and_privacy(as_user, live_server, people, make_employee):
    employee = as_user(people["employee"])
    employee.goto(f"{live_server.url}/support/tickets/new/")
    employee.fill("#id_title", "Printer not working")
    employee.select_option("#id_category", "HARDWARE")
    employee.fill("#id_description", "The store printer shows a paper jam.")
    employee.get_by_role("button", name="Raise ticket").click()
    ticket = Ticket.objects.get()

    other = as_user(make_employee(role=Role.EMPLOYEE))
    assert other.goto(f"{live_server.url}/support/tickets/{ticket.pk}/").status == 404

    admin = as_user(people["admin"])
    admin.goto(f"{live_server.url}/support/tickets/{ticket.pk}/")
    admin.get_by_role("button", name="Assign").click()
    admin.fill("#resolution", "Removed the jammed paper.")
    admin.get_by_role("button", name="Mark resolved").click()
    admin.wait_for_load_state()

    employee.reload()
    employee.get_by_role("button", name="Solved — close").click()
    employee.wait_for_load_state()
    ticket.refresh_from_db()
    assert ticket.status == TicketStatus.CLOSED
    shot(employee, "e2e-08-ticket-closed")


# --- E2E-09 … 12: reports, security, layout ---------------------------------------------------------------------


def test_e2e_09_report_csv_export(as_user, live_server, people, stocked):
    stocked()
    manager = as_user(people["manager"])
    manager.goto(f"{live_server.url}/reports/trial-balance/")
    with manager.expect_download() as info:
        manager.get_by_role("link", name="Export CSV").click()
    content = open(info.value.path(), encoding="utf-8-sig").read()
    assert "Code" in content and gl.INVENTORY in content


def test_e2e_10_script_in_a_name_is_shown_not_run(as_user, live_server, people, make_supplier):
    make_supplier(name="<script>window.__xss=1</script><img src=x onerror=window.__xss=2>")
    page = as_user(people["staff"])
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    page.goto(f"{live_server.url}/masters/suppliers/")
    expect(page.locator("body")).to_contain_text("<script>window.__xss=1</script>")
    assert page.evaluate("window.__xss === undefined") and dialogs == []


def test_e2e_11_phone_width_has_no_sideways_scroll(as_user, live_server, people):
    page = as_user(people["manager"], viewport={"width": 375, "height": 812})
    for path in ("/", "/sales/orders/feed/", "/procurement/orders/", "/inventory/"):
        page.goto(f"{live_server.url}{path}")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), path
    shot(page, "e2e-11-phone-dashboard")


def test_e2e_12_csrf_protected_post_without_token_is_refused(as_user, live_server, people, stocked):
    stocked()
    page = as_user(people["manager"])
    response = page.request.post(f"{live_server.url}/sales/orders/new/", form={"customer": "1"})
    assert response.status == 403
