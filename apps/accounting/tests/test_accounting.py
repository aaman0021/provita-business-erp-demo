"""Week 2 — accounting: vouchers, maker–checker, reversal, control accounts and system postings."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, Voucher, VoucherSource, VoucherStatus, VoucherType
from apps.accounts.models import Role
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock, issue_stock


@pytest.fixture
def chart(db):
    gl.ensure_chart()
    return {
        code: Account.objects.get(code=code) for code in (gl.CASH, gl.BANK, gl.CAPITAL, gl.CONSUMPTION, gl.INVENTORY)
    }


def jv():
    return VoucherType.objects.get(code="JV")


def _voucher(actor, chart, amount="1000.00", lines=None):
    amount = Decimal(amount)
    return gl.create_voucher(
        actor=actor,
        voucher_type=jv(),
        voucher_date=timezone.localdate(),
        narration="Owner puts cash in",
        lines=lines or [{"account": chart[gl.CASH], "debit": amount}, {"account": chart[gl.CAPITAL], "credit": amount}],
    )


@pytest.mark.django_db
class TestVouchers:
    def test_draft_then_posted_by_another_person(self, chart, manager_emp, admin_emp):
        voucher = _voucher(manager_emp, chart)
        assert voucher.status == VoucherStatus.DRAFT and voucher.number.startswith("JV-")
        assert chart[gl.CASH].balance() == 0  # drafts do not count
        gl.post_voucher(actor=admin_emp, voucher=voucher)
        voucher.refresh_from_db()
        assert voucher.status == VoucherStatus.POSTED and voucher.posted_by == admin_emp
        assert chart[gl.CASH].balance() == Decimal("1000.00") and chart[gl.CAPITAL].balance() == Decimal("1000.00")

    def test_nobody_posts_their_own_voucher_not_even_admins(self, chart, admin_emp):
        """Maker–checker, D15: no Administrator exemption for financial postings."""
        voucher = _voucher(admin_emp, chart)
        with pytest.raises(Exception, match="Another person must post"):
            gl.post_voucher(actor=admin_emp, voucher=voucher)

    @pytest.mark.parametrize(
        "lines, message",
        [
            ([("CASH", "100", "0")], "at least two lines"),
            ([("CASH", "100", "0"), ("CAPITAL", "0", "90")], "must be equal"),
            ([("CASH", "100", "100"), ("CAPITAL", "0", "100")], "either a debit or a credit"),
            ([("CASH", "0", "0"), ("CAPITAL", "0", "0")], "either a debit or a credit"),
            ([("CASH", "-5", "0"), ("CAPITAL", "0", "-5")], "negative"),
            ([("INVENTORY", "100", "0"), ("CAPITAL", "0", "100")], "control account"),
        ],
    )
    def test_invalid_vouchers_are_refused(self, chart, manager_emp, lines, message):
        codes = {"CASH": gl.CASH, "CAPITAL": gl.CAPITAL, "INVENTORY": gl.INVENTORY}
        with pytest.raises(Exception, match=message):
            _voucher(
                manager_emp,
                chart,
                lines=[{"account": chart[codes[a]], "debit": Decimal(d), "credit": Decimal(c)} for a, d, c in lines],
            )
        assert not Voucher.objects.exists()

    def test_reversal_cancels_a_posted_voucher(self, chart, manager_emp, admin_emp):
        voucher = _voucher(manager_emp, chart)
        gl.post_voucher(actor=admin_emp, voucher=voucher)
        with pytest.raises(Exception, match="reason"):
            gl.reverse_voucher(actor=manager_emp, voucher=voucher, reason=" ")
        reversal = gl.reverse_voucher(actor=manager_emp, voucher=voucher, reason="Entered twice")
        voucher.refresh_from_db()
        assert voucher.status == VoucherStatus.REVERSED and reversal.reversal_of == voucher
        assert chart[gl.CASH].balance() == 0 and chart[gl.CAPITAL].balance() == 0
        with pytest.raises(Exception, match="Only posted vouchers"):
            gl.reverse_voucher(actor=manager_emp, voucher=voucher, reason="again")

    def test_posted_vouchers_cannot_be_deleted(self, chart, manager_emp, admin_emp):
        voucher = _voucher(manager_emp, chart)
        gl.post_voucher(actor=admin_emp, voucher=voucher)
        with pytest.raises(Exception, match="Only draft vouchers"):
            gl.delete_draft(actor=manager_emp, voucher=voucher)

    def test_staff_cannot_create_or_post(self, chart, staff_emp, manager_emp):
        with pytest.raises(PermissionDenied):
            _voucher(staff_emp, chart)
        voucher = _voucher(manager_emp, chart)
        with pytest.raises(PermissionDenied):
            gl.post_voucher(actor=staff_emp, voucher=voucher)

    def test_deactivated_account_blocks_posting_a_draft(self, chart, manager_emp, admin_emp):
        extra = Account.objects.create(code="6900", name="Sundry", group=chart[gl.CASH].group)
        voucher = _voucher(
            manager_emp,
            chart,
            lines=[{"account": extra, "debit": Decimal("5")}, {"account": chart[gl.CAPITAL], "credit": Decimal("5")}],
        )
        Account.objects.filter(pk=extra.pk).update(is_active=False)
        with pytest.raises(Exception, match="inactive"):
            gl.post_voucher(actor=admin_emp, voucher=voucher)


@pytest.mark.django_db
class TestSystemPostings:
    def test_stock_movements_post_their_value(self, chart, admin_emp, make_product):
        product = make_product(cost_price=Decimal("20.00"))
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=10, reason=Reason.OPENING_BALANCE)
        issue_stock(actor=admin_emp, product=product, quantity=3, reason=Reason.INTERNAL_USE)
        assert chart[gl.INVENTORY].balance() == Decimal("140.00")  # (10 - 3) × 20
        assert chart[gl.CAPITAL].balance() == Decimal("200.00") and chart[gl.CONSUMPTION].balance() == Decimal("60.00")
        assert Voucher.objects.filter(source=VoucherSource.STOCK, status=VoucherStatus.POSTED).count() == 2

    def test_goods_receipt_is_valued_at_the_order_price(
        self, chart, staff_emp, manager_emp, make_supplier, make_product
    ):
        from apps.purchasing import services as po

        product = make_product(cost_price=Decimal("10.00"))
        order = po.create_po(
            actor=staff_emp,
            supplier=make_supplier(),
            order_date=timezone.localdate(),
            lines=[{"product": product, "quantity": 4, "unit_cost": Decimal("12.50")}],
        )
        po.submit_po(actor=staff_emp, po=order)
        po.approve_po(actor=manager_emp, po=order)
        po.receive_goods(
            actor=staff_emp, po=order, quantities={order.lines.get().pk: 4}, received_date=timezone.localdate()
        )
        assert chart[gl.INVENTORY].balance() == Decimal("50.00")
        assert gl.account(gl.GRNI).balance() == Decimal("50.00")

    def test_transfers_post_nothing_and_books_stay_balanced(self, chart, admin_emp, staff_emp, make_product):
        from apps.inventory.models import Warehouse
        from apps.inventory.services import create_transfer, default_warehouse

        product = make_product(cost_price=Decimal("3.00"))
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=10, reason=Reason.OPENING_BALANCE)
        before = Voucher.objects.count()
        create_transfer(
            actor=staff_emp,
            kind="TRANSFER",
            from_warehouse=default_warehouse(),
            to_warehouse=Warehouse.objects.create(code="WH-T", name="T"),
            lines=[{"product": product, "quantity": 4}],
        )
        assert Voucher.objects.count() == before
        rows = gl.trial_balance()
        assert sum(r["debit"] for r in rows) == sum(r["credit"] for r in rows)

    def test_system_vouchers_cannot_be_reversed_by_hand(self, chart, admin_emp, manager_emp, make_product):
        adjust_stock(actor=admin_emp, product=make_product(), direction="IN", quantity=1, reason=Reason.OPENING_BALANCE)
        voucher = Voucher.objects.get(source=VoucherSource.STOCK)
        with pytest.raises(Exception, match="System vouchers"):
            gl.reverse_voucher(actor=manager_emp, voucher=voucher, reason="no")


@pytest.mark.django_db
class TestScreens:
    def test_voucher_form_creates_a_draft(self, client_for, manager_emp, chart):
        response = client_for(manager_emp).post(
            reverse("accounting:voucher_create"),
            {
                "voucher_type": jv().pk,
                "voucher_date": timezone.localdate().isoformat(),
                "narration": "Petty cash",
                "lines-TOTAL_FORMS": "2",
                "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "2",
                "lines-MAX_NUM_FORMS": "1000",
                "lines-0-account": chart[gl.CASH].pk,
                "lines-0-debit": "250",
                "lines-1-account": chart[gl.BANK].pk,
                "lines-1-credit": "250",
            },
        )
        assert response.status_code == 302 and Voucher.objects.get().status == VoucherStatus.DRAFT

    def test_own_draft_shows_no_post_button(self, client_for, manager_emp, chart):
        voucher = _voucher(manager_emp, chart)
        html = client_for(manager_emp).get(reverse("accounting:voucher_detail", args=[voucher.pk])).content.decode()
        assert (
            "another person must post it" in html and reverse("accounting:voucher_post", args=[voucher.pk]) not in html
        )

    def test_trial_balance_report_balances(self, client_for, manager_emp, admin_emp, chart, make_product):
        adjust_stock(actor=admin_emp, product=make_product(), direction="IN", quantity=2, reason=Reason.OPENING_BALANCE)
        html = client_for(manager_emp).get(reverse("reports:trial_balance")).content.decode()
        assert "Difference — balanced" in html

    @pytest.mark.parametrize("role", [Role.STAFF, Role.HR_OFFICER, Role.EMPLOYEE])
    def test_accounting_is_closed_to_other_roles(self, client_for, make_employee, role):
        client = client_for(make_employee(role=role))
        for name in ("accounting:voucher_list", "accounting:account_list", "reports:journal", "reports:trial_balance"):
            assert client.get(reverse(name)).status_code == 403
