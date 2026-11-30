"""Week 2 — sales: price chart, DOC bookings and distribution, orders with credit limit, delivery
(stock out + cost of goods sold), invoices and money receipts, screens."""

from datetime import timedelta
from decimal import Decimal
from itertools import count

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, Voucher, VoucherSource
from apps.accounts.models import Role
from apps.catalog.models import ItemGroup
from apps.core.exceptions import BusinessRuleError
from apps.inventory.models import Reason
from apps.inventory.services import InsufficientStockError, adjust_stock
from apps.sales import services as svc
from apps.sales.models import (
    BookingStatus,
    Customer,
    InvoiceStatus,
    OrderKind,
    SalesInvoice,
    SalesOrder,
    SalesPrice,
    SOStatus,
)

TODAY = timezone.localdate
_n = count(1)


@pytest.fixture
def make_customer(db):
    def _make(limit="100000.00", **extra):
        n = next(_n)
        return Customer.objects.create(code=f"CU-{n:04d}", name=f"Customer {n}", credit_limit=Decimal(limit), **extra)

    return _make


@pytest.fixture
def stocked(make_product, admin_emp):
    """A product with stock (cost 10.00, selling price 12.00)."""

    def _make(qty=100, **extra):
        product = make_product(**extra)
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=qty, reason=Reason.OPENING_BALANCE)
        product.refresh_from_db()
        return product

    return _make


@pytest.fixture
def chick(make_category, stocked):
    group, _ = ItemGroup.objects.get_or_create(code="DOC", defaults={"name": "Day-old chicks"})
    return stocked(qty=5000, category=make_category(item_group=group), selling_price=Decimal("55.00"))


def _feed_order(actor, customer, product, qty=10, **extra):
    return svc.create_feed_order(
        actor=actor, customer=customer, order_date=TODAY(), lines=[{"product": product, "quantity": qty}], **extra
    )


def _approved(staff, manager, customer, product, qty=10):
    order = _feed_order(staff, customer, product, qty)
    svc.submit_order(actor=staff, order=order)
    svc.approve_order(actor=manager, order=order)
    order.refresh_from_db()
    return order


def _deliver_all(actor, order):
    return svc.create_delivery(
        actor=actor,
        order=order,
        quantities={line.pk: line.outstanding for line in order.lines.all()},
        delivery_date=TODAY(),
    )


def _bank():
    gl.ensure_chart()
    return Account.objects.get(code=gl.BANK)


@pytest.mark.django_db
class TestPrices:
    def test_price_chart_date_wins_over_selling_price(self, stocked):
        product = stocked()
        assert svc.current_price(product) == Decimal("12.00")
        SalesPrice.objects.create(product=product, price=Decimal("13.00"), effective_from=TODAY() - timedelta(days=10))
        SalesPrice.objects.create(product=product, price=Decimal("14.00"), effective_from=TODAY() + timedelta(days=5))
        assert svc.current_price(product) == Decimal("13.00")
        assert svc.current_price(product, TODAY() + timedelta(days=6)) == Decimal("14.00")

    def test_order_takes_the_chart_price(self, stocked, make_customer, staff_emp):
        product = stocked()
        SalesPrice.objects.create(product=product, price=Decimal("15.50"), effective_from=TODAY())
        order = _feed_order(staff_emp, make_customer(), product, qty=4)
        assert order.lines.get().unit_price == Decimal("15.50") and order.total == Decimal("62.00")

    def test_one_price_per_item_and_date(self, stocked):
        product = stocked()
        SalesPrice.objects.create(product=product, price=Decimal("1"), effective_from=TODAY())
        with pytest.raises(IntegrityError), transaction.atomic():
            SalesPrice.objects.create(product=product, price=Decimal("2"), effective_from=TODAY())


@pytest.mark.django_db
class TestOrders:
    def test_draft_submit_approve(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked())
        assert order.status == SOStatus.APPROVED and order.number.startswith("SO-") and order.decided_by == manager_emp

    def test_manager_cannot_approve_own_order(self, stocked, make_customer, manager_emp):
        order = _feed_order(manager_emp, make_customer(), stocked())
        svc.submit_order(actor=manager_emp, order=order)
        with pytest.raises(BusinessRuleError, match="your own"):
            svc.approve_order(actor=manager_emp, order=order)

    def test_staff_cannot_approve(self, stocked, make_customer, staff_emp, make_employee):
        order = _feed_order(staff_emp, make_customer(), stocked())
        svc.submit_order(actor=staff_emp, order=order)
        with pytest.raises(PermissionDenied):
            svc.approve_order(actor=make_employee(Role.STAFF), order=order)

    def test_credit_limit_blocks_approval(self, stocked, make_customer, staff_emp, manager_emp):
        customer = make_customer(limit="100.00")
        order = _feed_order(staff_emp, customer, stocked(), qty=10)  # 10 × 12 = 120 > 100
        svc.submit_order(actor=staff_emp, order=order)
        with pytest.raises(BusinessRuleError, match="Credit limit exceeded"):
            svc.approve_order(actor=manager_emp, order=order)
        order.refresh_from_db()
        assert order.status == SOStatus.SUBMITTED

    def test_credit_counts_open_orders_and_unpaid_invoices(self, stocked, make_customer, staff_emp, manager_emp):
        customer = make_customer(limit="250.00")
        product = stocked()
        first = _approved(staff_emp, manager_emp, customer, product, qty=10)  # 120 open
        svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, first), invoice_date=TODAY(), due_date=TODAY()
        )
        assert svc.credit_exposure(customer) == Decimal("120.00")  # now an unpaid invoice, not counted twice
        second = _feed_order(staff_emp, customer, product, qty=11)  # 132 → 252 > 250
        svc.submit_order(actor=staff_emp, order=second)
        with pytest.raises(BusinessRuleError, match="Credit limit"):
            svc.approve_order(actor=manager_emp, order=second)

    def test_reject_needs_reason(self, stocked, make_customer, staff_emp, manager_emp):
        order = _feed_order(staff_emp, make_customer(), stocked())
        svc.submit_order(actor=staff_emp, order=order)
        with pytest.raises(BusinessRuleError, match="reason"):
            svc.reject_order(actor=manager_emp, order=order, reason="")
        svc.reject_order(actor=manager_emp, order=order, reason="Wrong customer")
        order.refresh_from_db()
        assert order.status == SOStatus.REJECTED

    def test_chicks_not_on_feed_orders(self, chick, make_customer, staff_emp):
        with pytest.raises(BusinessRuleError, match="DOC booking"):
            _feed_order(staff_emp, make_customer(), chick)

    def test_inactive_customer_refused(self, stocked, make_customer, staff_emp):
        with pytest.raises(BusinessRuleError, match="inactive"):
            _feed_order(staff_emp, make_customer(is_active=False), stocked())

    def test_hr_and_employee_refused(self, stocked, make_customer, make_employee):
        for role in (Role.HR_OFFICER, Role.EMPLOYEE):
            with pytest.raises(PermissionDenied):
                _feed_order(make_employee(role), make_customer(), stocked())


@pytest.mark.django_db
class TestDelivery:
    def test_delivery_takes_stock_out_and_posts_cogs(self, stocked, make_customer, staff_emp, manager_emp):
        product = stocked(qty=100)
        order = _approved(staff_emp, manager_emp, make_customer(), product, qty=30)
        cogs_before = gl.account(gl.COGS).balance()
        delivery = svc.create_delivery(
            actor=staff_emp, order=order, quantities={order.lines.get().pk: 20}, delivery_date=TODAY()
        )
        product.refresh_from_db()
        order.refresh_from_db()
        assert product.quantity_on_hand == 80 and order.status == SOStatus.PARTIALLY_DELIVERED
        assert delivery.number.startswith("DO-") and delivery.amount == Decimal("240.00")
        assert gl.account(gl.COGS).balance() - cogs_before == Decimal("200.00")  # 20 × cost 10.00
        _deliver_all(staff_emp, order)
        order.refresh_from_db()
        assert order.status == SOStatus.DELIVERED

    def test_cannot_deliver_more_than_ordered(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=5)
        with pytest.raises(BusinessRuleError, match="still to deliver"):
            svc.create_delivery(
                actor=staff_emp, order=order, quantities={order.lines.get().pk: 6}, delivery_date=TODAY()
            )

    def test_cannot_deliver_more_than_in_stock(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(qty=3), qty=5)
        with pytest.raises(InsufficientStockError):
            _deliver_all(staff_emp, order)
        assert not order.deliveries.exists()  # all or nothing

    def test_unapproved_order_not_delivered(self, stocked, make_customer, staff_emp):
        order = _feed_order(staff_emp, make_customer(), stocked())
        with pytest.raises(BusinessRuleError, match="only approved"):
            _deliver_all(staff_emp, order)

    def test_delivered_order_cannot_be_cancelled(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=5)
        svc.create_delivery(actor=staff_emp, order=order, quantities={order.lines.get().pk: 1}, delivery_date=TODAY())
        with pytest.raises(BusinessRuleError, match="has deliveries"):
            svc.cancel_order(actor=staff_emp, order=order)


@pytest.mark.django_db
class TestInvoiceAndReceipt:
    def test_invoice_posts_receivable_and_sales(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=10)
        delivery = _deliver_all(staff_emp, order)
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=delivery, invoice_date=TODAY(), due_date=TODAY() + timedelta(days=30)
        )
        assert invoice.amount == Decimal("120.00") and invoice.number.startswith("INV-")
        assert invoice.voucher.source == VoucherSource.SALES_INVOICE
        assert gl.account(gl.RECEIVABLE).balance() == Decimal("120.00")
        assert gl.account(gl.SALES_FEED).balance() == Decimal("120.00")
        with pytest.raises(BusinessRuleError, match="already invoiced"):
            svc.create_invoice(actor=manager_emp, delivery=delivery, invoice_date=TODAY(), due_date=TODAY())

    def test_doc_sales_go_to_the_doc_sales_account(self, chick, make_customer, staff_emp, manager_emp):
        booking = svc.create_booking(
            actor=staff_emp, customer=make_customer(), product=chick, hatch_date=TODAY(), quantity=100
        )
        svc.distribute_hatch(actor=manager_emp, product=chick, hatch_date=TODAY(), available=1000)
        order = svc.create_doc_order(actor=staff_emp, booking=booking)
        svc.submit_order(actor=staff_emp, order=order)
        svc.approve_order(actor=manager_emp, order=order)
        order.refresh_from_db()
        svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        assert gl.account(gl.SALES_DOC).balance() == Decimal("5500.00")  # 100 × 55.00

    def test_receipts_partial_then_full(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=10)
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        bank = _bank()
        r1 = svc.receive_payment(
            actor=manager_emp, invoice=invoice, bank_account=bank, receipt_date=TODAY(), amount="20"
        )
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PARTIALLY_PAID and r1.voucher.source == VoucherSource.MONEY_RECEIPT
        with pytest.raises(BusinessRuleError, match="more than"):
            svc.receive_payment(
                actor=manager_emp, invoice=invoice, bank_account=bank, receipt_date=TODAY(), amount="100.01"
            )
        svc.receive_payment(actor=manager_emp, invoice=invoice, bank_account=bank, receipt_date=TODAY(), amount="100")
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PAID and gl.account(gl.RECEIVABLE).balance() == 0
        assert bank.balance() == Decimal("120.00")

    def test_receipt_into_non_bank_account_refused(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked())
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        with pytest.raises(BusinessRuleError, match="bank or cash"):
            svc.receive_payment(
                actor=manager_emp,
                invoice=invoice,
                bank_account=gl.account(gl.CAPITAL),
                receipt_date=TODAY(),
                amount="1",
            )

    def test_staff_cannot_invoice(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked())
        with pytest.raises(PermissionDenied):
            svc.create_invoice(
                actor=staff_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
            )

    def test_received_cannot_exceed_amount_in_database(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked())
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            SalesInvoice.objects.filter(pk=invoice.pk).update(received_amount=Decimal("999"))

    def test_trial_balance_balances_after_a_full_sale(self, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=10)
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        svc.receive_payment(actor=manager_emp, invoice=invoice, bank_account=_bank(), receipt_date=TODAY(), amount="50")
        rows = gl.trial_balance(TODAY())
        assert sum(r["debit"] for r in rows) == sum(r["credit"] for r in rows) > 0


@pytest.mark.django_db
class TestBookings:
    def test_booking_rate_from_price_chart_on_hatch_date(self, chick, make_customer, staff_emp):
        hatch = TODAY() + timedelta(days=21)
        SalesPrice.objects.create(product=chick, price=Decimal("48.00"), effective_from=hatch)
        booking = svc.create_booking(
            actor=staff_emp, customer=make_customer(), product=chick, hatch_date=hatch, quantity=500
        )
        assert booking.rate == Decimal("48.00") and booking.status == BookingStatus.BOOKED

    def test_only_chick_items_and_future_hatches(self, chick, stocked, make_customer, staff_emp):
        with pytest.raises(BusinessRuleError, match="chick item"):
            svc.create_booking(
                actor=staff_emp, customer=make_customer(), product=stocked(), hatch_date=TODAY(), quantity=1
            )
        with pytest.raises(BusinessRuleError, match="past"):
            svc.create_booking(
                actor=staff_emp,
                customer=make_customer(),
                product=chick,
                hatch_date=TODAY() - timedelta(days=1),
                quantity=1,
            )

    def test_distribution_first_come_first_served(self, chick, make_customer, staff_emp, manager_emp):
        hatch = TODAY() + timedelta(days=7)
        first, second, third = (
            svc.create_booking(actor=staff_emp, customer=make_customer(), product=chick, hatch_date=hatch, quantity=q)
            for q in (500, 400, 300)
        )
        svc.distribute_hatch(actor=manager_emp, product=chick, hatch_date=hatch, available=700)
        for b in (first, second, third):
            b.refresh_from_db()
        assert (first.allocated_quantity, second.allocated_quantity, third.allocated_quantity) == (500, 200, 0)
        assert (first.status, second.status, third.status) == (
            BookingStatus.CONFIRMED,
            BookingStatus.CONFIRMED,
            BookingStatus.BOOKED,
        )

    def test_staff_cannot_distribute(self, chick, staff_emp):
        with pytest.raises(PermissionDenied):
            svc.distribute_hatch(actor=staff_emp, product=chick, hatch_date=TODAY(), available=10)

    def test_doc_order_from_confirmed_booking_only(self, chick, make_customer, staff_emp, manager_emp):
        booking = svc.create_booking(
            actor=staff_emp, customer=make_customer(), product=chick, hatch_date=TODAY(), quantity=300
        )
        with pytest.raises(BusinessRuleError, match="no confirmed chicks"):
            svc.create_doc_order(actor=staff_emp, booking=booking)
        svc.distribute_hatch(actor=manager_emp, product=chick, hatch_date=TODAY(), available=200)
        order = svc.create_doc_order(actor=staff_emp, booking=booking)
        booking.refresh_from_db()
        line = order.lines.get()
        assert order.kind == OrderKind.DOC and line.quantity == 200 and line.unit_price == Decimal("55.00")
        assert booking.status == BookingStatus.ORDERED
        with pytest.raises(BusinessRuleError):
            svc.create_doc_order(actor=staff_emp, booking=booking)

    def test_rejected_doc_order_returns_the_booking(self, chick, make_customer, staff_emp, manager_emp):
        booking = svc.create_booking(
            actor=staff_emp, customer=make_customer(), product=chick, hatch_date=TODAY(), quantity=10
        )
        svc.distribute_hatch(actor=manager_emp, product=chick, hatch_date=TODAY(), available=10)
        order = svc.create_doc_order(actor=staff_emp, booking=booking)
        svc.submit_order(actor=staff_emp, order=order)
        svc.reject_order(actor=manager_emp, order=order, reason="Farm not ready")
        booking.refresh_from_db()
        assert booking.status == BookingStatus.CONFIRMED

    def test_doc_order_needs_booking_in_database(self, make_customer, staff_emp):
        from apps.inventory.services import default_warehouse

        with pytest.raises(IntegrityError), transaction.atomic():
            SalesOrder.objects.create(
                kind=OrderKind.DOC,
                customer=make_customer(),
                order_date=TODAY(),
                warehouse=default_warehouse(),
                created_by=staff_emp,
            )


@pytest.mark.django_db
class TestScreens:
    def test_full_feed_sale_through_the_screens(self, client_for, stocked, make_customer, staff_emp, manager_emp):
        product, customer = stocked(qty=50), make_customer()

        def staff():
            return client_for(staff_emp)

        def manager():
            return client_for(manager_emp)

        r = staff().post(
            reverse("sales:order_create"),
            {
                "customer": customer.pk,
                "order_date": TODAY().isoformat(),
                "warehouse": "",
                "notes": "",
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1",
                "lines-MAX_NUM_FORMS": "1000",
                "lines-0-product": product.pk,
                "lines-0-quantity": "8",
            },
        )
        order = SalesOrder.objects.get()
        assert r.status_code == 302 and r.url == reverse("sales:order_detail", args=[order.pk])
        assert staff().post(reverse("sales:order_submit", args=[order.pk])).status_code == 302
        html = manager().get(reverse("sales:order_detail", args=[order.pk])).content.decode()
        assert "Credit check" in html and "Approve" in html
        manager().post(reverse("sales:order_approve", args=[order.pk]))
        order.refresh_from_db()
        assert order.status == SOStatus.APPROVED
        line = order.lines.get()
        r = staff().post(
            reverse("sales:delivery_create", args=[order.pk]),
            {"delivery_date": TODAY().isoformat(), f"qty_{line.pk}": "8", "vehicle_no": "DM-TA-1"},
        )
        delivery = order.deliveries.get()
        assert r.status_code == 302 and delivery.vehicle_no == "DM-TA-1"
        r = manager().post(
            reverse("sales:invoice_create", args=[delivery.pk]),
            {"invoice_date": TODAY().isoformat(), "due_date": TODAY().isoformat()},
        )
        invoice = SalesInvoice.objects.get()
        assert r.status_code == 302 and invoice.amount == Decimal("96.00")
        r = manager().post(
            reverse("sales:receipt_create", args=[invoice.pk]),
            {"bank_account": _bank().pk, "receipt_date": TODAY().isoformat(), "amount": "96.00", "reference": ""},
        )
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PAID

    def test_over_receipt_shows_error_and_posts_nothing(
        self, client_for, stocked, make_customer, staff_emp, manager_emp
    ):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked())
        invoice = svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        r = client_for(manager_emp).post(
            reverse("sales:receipt_create", args=[invoice.pk]),
            {"bank_account": _bank().pk, "receipt_date": TODAY().isoformat(), "amount": "500"},
            follow=True,
        )
        assert "less than or equal to" in r.content.decode()
        assert not Voucher.objects.filter(source=VoucherSource.MONEY_RECEIPT).exists()

    def test_lists_render(self, client_for, manager_emp):
        client = client_for(manager_emp)
        for name in (
            "booking_list",
            "distribution",
            "feed_orders",
            "doc_orders",
            "delivery_list",
            "invoice_list",
            "customer_list",
            "sales_price_list",
        ):
            assert client.get(reverse(f"sales:{name}")).status_code == 200, name
        assert client.get(reverse("reports:sales")).status_code == 200

    def test_sales_report_groups(self, client_for, stocked, make_customer, staff_emp, manager_emp):
        order = _approved(staff_emp, manager_emp, make_customer(), stocked(), qty=10)
        svc.create_invoice(
            actor=manager_emp, delivery=_deliver_all(staff_emp, order), invoice_date=TODAY(), due_date=TODAY()
        )
        client = client_for(manager_emp)
        for group in ("item", "customer", "sales_person", "kind"):
            html = client.get(reverse("reports:sales"), {"group_by": group}).content.decode()
            assert "120.00" in html, group

    def test_staff_sees_orders_not_invoices(self, client_for, staff_emp):
        client = client_for(staff_emp)
        assert client.get(reverse("sales:feed_orders")).status_code == 200
        assert client.get(reverse("sales:invoice_list")).status_code == 403
        assert client.get(reverse("reports:sales")).status_code == 403
