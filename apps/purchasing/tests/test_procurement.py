"""Week 2 — procurement documents: requisition → comparative statement → PO → GRN → invoice → payment."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, Voucher, VoucherSource
from apps.accounts.models import Role
from apps.core.exceptions import BusinessRuleError
from apps.purchasing import procurement as svc
from apps.purchasing import services as po_svc
from apps.purchasing.models import (
    ComparativeStatement,
    CSStatus,
    InvoiceStatus,
    POStatus,
    PRStatus,
    PurchaseInvoice,
)
from apps.purchasing.models import (
    GoodsReceipt as GoodsReceiptModel,
)

TODAY = timezone.localdate


@pytest.fixture
def make_pr(make_product):
    def _make(actor, *, quantities=(10, 4), products=None, steps=(), approver=None):
        products = products or [make_product() for _ in quantities]
        pr = svc.create_requisition(
            actor=actor,
            department="Feed mill",
            purpose="Monthly raw material",
            lines=[{"product": p, "quantity": q} for p, q in zip(products, quantities, strict=True)],
        )
        if "submit" in steps:
            svc.submit_requisition(actor=actor, pr=pr)
        if "approve" in steps:
            svc.approve_requisition(actor=approver, pr=pr)
        pr.refresh_from_db()
        return pr

    return _make


def _quote(actor, cs, supplier, prices):
    lines = list(cs.requisition.lines.all())
    return svc.add_quotation(
        actor=actor,
        cs=cs,
        supplier=supplier,
        prices={line.pk: Decimal(p) for line, p in zip(lines, prices, strict=True)},
    )


@pytest.fixture
def bought(make_pr, make_supplier, staff_emp, manager_emp, admin_emp):
    """A requisition taken all the way to a received purchase order. Returns (po, receipt)."""
    pr = make_pr(staff_emp, steps=("submit", "approve"), approver=manager_emp)
    cs = svc.create_statement(actor=staff_emp, pr=pr)
    q = _quote(staff_emp, cs, make_supplier(), ["50.00", "200.00"])  # 10×50 + 4×200 = 1300
    po = svc.choose_quotation(actor=manager_emp, cs=cs, quotation=q)
    po_svc.submit_po(actor=manager_emp, po=po)
    po_svc.approve_po(actor=admin_emp, po=po)
    po.refresh_from_db()
    receipt = po_svc.receive_goods(
        actor=staff_emp,
        po=po,
        quantities={line.pk: line.quantity_ordered for line in po.lines.all()},
        received_date=TODAY(),
    )
    return po, receipt


def _invoice(actor, receipt, no="INV-1", **extra):
    return svc.create_invoice(
        actor=actor,
        receipt=receipt,
        supplier_invoice_no=no,
        invoice_date=TODAY(),
        due_date=TODAY() + timedelta(days=30),
        **extra,
    )


def _bank():
    gl.ensure_chart()
    return Account.objects.get(code=gl.BANK)


@pytest.mark.django_db
class TestRequisitions:
    def test_draft_submit_approve(self, make_pr, staff_emp, manager_emp):
        pr = make_pr(staff_emp)
        assert pr.status == PRStatus.DRAFT and pr.number.startswith("PR-") and pr.lines.count() == 2
        svc.submit_requisition(actor=staff_emp, pr=pr)
        svc.approve_requisition(actor=manager_emp, pr=pr)
        pr.refresh_from_db()
        assert pr.status == PRStatus.APPROVED and pr.decided_by == manager_emp

    def test_manager_cannot_approve_own_requisition(self, make_pr, manager_emp):
        pr = make_pr(manager_emp, steps=("submit",))
        with pytest.raises(BusinessRuleError, match="your own"):
            svc.approve_requisition(actor=manager_emp, pr=pr)

    def test_admin_may_approve_own(self, make_pr, admin_emp):
        """Administrators are exempt for approvals (D6) — but not for money postings (D15)."""
        pr = make_pr(admin_emp, steps=("submit", "approve"), approver=admin_emp)
        assert pr.status == PRStatus.APPROVED

    def test_staff_cannot_approve(self, make_pr, staff_emp, make_employee):
        pr = make_pr(staff_emp, steps=("submit",))
        with pytest.raises(PermissionDenied):
            svc.approve_requisition(actor=make_employee(Role.STAFF), pr=pr)

    def test_reject_needs_reason(self, make_pr, staff_emp, manager_emp):
        pr = make_pr(staff_emp, steps=("submit",))
        with pytest.raises(BusinessRuleError, match="reason"):
            svc.reject_requisition(actor=manager_emp, pr=pr, reason="  ")
        svc.reject_requisition(actor=manager_emp, pr=pr, reason="Budget closed")
        pr.refresh_from_db()
        assert pr.status == PRStatus.REJECTED and pr.decision_note == "Budget closed"

    def test_only_the_requester_submits(self, make_pr, staff_emp, make_employee):
        pr = make_pr(staff_emp)
        with pytest.raises(BusinessRuleError, match="raised the requisition"):
            svc.submit_requisition(actor=make_employee(Role.STAFF), pr=pr)

    def test_cannot_approve_a_draft(self, make_pr, staff_emp, manager_emp):
        pr = make_pr(staff_emp)
        with pytest.raises(BusinessRuleError, match="not possible"):
            svc.approve_requisition(actor=manager_emp, pr=pr)

    @pytest.mark.parametrize("qty", [0, -1, 10_000_001])
    def test_quantity_range(self, make_pr, staff_emp, qty):
        with pytest.raises(BusinessRuleError, match="quantity"):
            make_pr(staff_emp, quantities=(qty,))

    def test_same_item_twice_refused(self, make_pr, make_product, staff_emp):
        p = make_product()
        with pytest.raises(BusinessRuleError, match="more than once"):
            make_pr(staff_emp, quantities=(1, 2), products=[p, p])

    def test_hr_and_employee_refused(self, make_pr, make_employee):
        for role in (Role.HR_OFFICER, Role.EMPLOYEE):
            with pytest.raises(PermissionDenied):
                make_pr(make_employee(role))


@pytest.mark.django_db
class TestComparativeStatement:
    def test_needs_an_approved_requisition(self, make_pr, staff_emp):
        pr = make_pr(staff_emp, steps=("submit",))
        with pytest.raises(BusinessRuleError, match="approved requisition"):
            svc.create_statement(actor=staff_emp, pr=pr)

    def test_choose_cheapest_creates_draft_po_at_quoted_prices(self, make_pr, make_supplier, staff_emp, manager_emp):
        pr = make_pr(staff_emp, steps=("submit", "approve"), approver=manager_emp)
        cs = svc.create_statement(actor=staff_emp, pr=pr)
        dear = _quote(staff_emp, cs, make_supplier(), ["60.00", "210.00"])
        cheap = _quote(staff_emp, cs, make_supplier(), ["50.00", "200.00"])
        assert cheap.total == Decimal("1300.00") and dear.total == Decimal("1440.00")
        po = svc.choose_quotation(actor=manager_emp, cs=cs, quotation=cheap)
        cs.refresh_from_db()
        pr.refresh_from_db()
        assert po.status == POStatus.DRAFT and po.supplier == cheap.supplier
        assert sorted(line.unit_cost for line in po.lines.all()) == [Decimal("50.00"), Decimal("200.00")]
        assert cs.status == CSStatus.DECIDED and cs.purchase_order == po and pr.status == PRStatus.ORDERED

    def test_not_cheapest_needs_justification(self, make_pr, make_supplier, staff_emp, manager_emp):
        pr = make_pr(staff_emp, steps=("submit", "approve"), approver=manager_emp)
        cs = svc.create_statement(actor=staff_emp, pr=pr)
        dear = _quote(staff_emp, cs, make_supplier(), ["60.00", "210.00"])
        _quote(staff_emp, cs, make_supplier(), ["50.00", "200.00"])
        with pytest.raises(BusinessRuleError, match="justification"):
            svc.choose_quotation(actor=manager_emp, cs=cs, quotation=dear)
        svc.choose_quotation(actor=manager_emp, cs=cs, quotation=dear, justification="Delivers in 2 days")
        cs.refresh_from_db()
        assert cs.chosen == dear and cs.justification == "Delivers in 2 days"

    def test_preparer_cannot_choose(self, make_pr, make_supplier, manager_emp, admin_emp):
        pr = make_pr(admin_emp, steps=("submit", "approve"), approver=admin_emp)
        cs = svc.create_statement(actor=manager_emp, pr=pr)
        q = _quote(manager_emp, cs, make_supplier(), ["1", "1"])
        with pytest.raises(BusinessRuleError, match="prepared the statement"):
            svc.choose_quotation(actor=manager_emp, cs=cs, quotation=q)

    def test_every_line_priced_and_one_quote_per_supplier(self, make_pr, make_supplier, staff_emp, manager_emp):
        pr = make_pr(staff_emp, steps=("submit", "approve"), approver=manager_emp)
        cs = svc.create_statement(actor=staff_emp, pr=pr)
        supplier = make_supplier()
        first = pr.lines.first()
        with pytest.raises(BusinessRuleError, match="every item"):
            svc.add_quotation(actor=staff_emp, cs=cs, supplier=supplier, prices={first.pk: Decimal("1")})
        _quote(staff_emp, cs, supplier, ["1", "1"])
        with pytest.raises(BusinessRuleError, match="already quoted"):
            _quote(staff_emp, cs, supplier, ["2", "2"])

    def test_one_statement_per_requisition_and_closed_after_decision(
        self, make_pr, make_supplier, staff_emp, manager_emp
    ):
        pr = make_pr(staff_emp, steps=("submit", "approve"), approver=manager_emp)
        cs = svc.create_statement(actor=staff_emp, pr=pr)
        with pytest.raises(BusinessRuleError, match="already has"):
            svc.create_statement(actor=staff_emp, pr=pr)
        q = _quote(staff_emp, cs, make_supplier(), ["1", "1"])
        svc.choose_quotation(actor=manager_emp, cs=cs, quotation=q)
        with pytest.raises(BusinessRuleError, match="decided"):
            _quote(staff_emp, cs, make_supplier(), ["1", "1"])
        with pytest.raises(BusinessRuleError, match="decided"):
            svc.choose_quotation(actor=manager_emp, cs=cs, quotation=q)


@pytest.mark.django_db
class TestPurchaseInvoice:
    def test_invoice_posts_grni_to_payable(self, bought, manager_emp):
        _, receipt = bought
        assert svc.invoiceable(GoodsReceiptModel.objects.all()) == [receipt]
        invoice = _invoice(manager_emp, receipt)
        assert invoice.amount == Decimal("1300.00") and invoice.number.startswith("PI-")
        assert invoice.status == InvoiceStatus.UNPAID and invoice.outstanding == Decimal("1300.00")
        voucher = invoice.voucher
        assert voucher.source == VoucherSource.PURCHASE_INVOICE and voucher.source_ref == invoice.number
        debit, credit = voucher.totals()
        assert debit == credit == Decimal("1300.00")
        # GRN posted Cr GRNI 1300; the invoice clears it and moves the debt to Accounts payable.
        assert gl.account(gl.GRNI).balance() == 0
        assert gl.account(gl.PAYABLE).balance() == Decimal("1300.00")

    def test_three_way_match_refuses_a_wrong_total(self, bought, manager_emp):
        _, receipt = bought
        with pytest.raises(BusinessRuleError, match="does not match"):
            _invoice(manager_emp, receipt, amount=Decimal("1350.00"))
        assert (
            not PurchaseInvoice.objects.exists()
            and not Voucher.objects.filter(source=VoucherSource.PURCHASE_INVOICE).exists()
        )

    def test_partial_receipt_is_invoiced_at_received_quantity(self, make_po, staff_emp, manager_emp, admin_emp):
        po = make_po(staff_emp, quantities=(10,), steps=("submit", "approve"), approver=manager_emp)
        line = po.lines.get()
        receipt = po_svc.receive_goods(actor=staff_emp, po=po, quantities={line.pk: 4}, received_date=TODAY())
        assert _invoice(admin_emp, receipt).amount == Decimal("40.00")  # 4 × 10.00, not the ordered 10

    def test_one_invoice_per_receipt_and_number_once_per_supplier(self, bought, manager_emp):
        _, receipt = bought
        _invoice(manager_emp, receipt)
        with pytest.raises(BusinessRuleError, match="already invoiced"):
            _invoice(manager_emp, receipt, no="INV-2")

    def test_due_date_before_invoice_date_refused(self, bought, manager_emp):
        _, receipt = bought
        with pytest.raises(BusinessRuleError, match="due date"):
            svc.create_invoice(
                actor=manager_emp,
                receipt=receipt,
                supplier_invoice_no="X",
                invoice_date=TODAY(),
                due_date=TODAY() - timedelta(days=1),
            )

    def test_receipt_from_before_accounting_is_not_invoiced(self, bought, manager_emp):
        """Its value is already in the opening balance; invoicing it would leave GRNI negative."""
        _, receipt = bought
        refs = [line.stock_movement.reference for line in receipt.lines.select_related("stock_movement")]
        Voucher.objects.filter(source_ref__in=refs).update(source_ref="BEFORE-ACCOUNTING")
        with pytest.raises(BusinessRuleError, match="before accounting started"):
            _invoice(manager_emp, receipt)
        assert svc.invoiceable(GoodsReceiptModel.objects.all()) == []

    def test_staff_cannot_enter_invoices(self, bought, staff_emp):
        _, receipt = bought
        with pytest.raises(PermissionDenied):
            _invoice(staff_emp, receipt)

    def test_paid_cannot_exceed_amount_in_database(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(IntegrityError), transaction.atomic():
            PurchaseInvoice.objects.filter(pk=invoice.pk).update(paid_amount=Decimal("9999.00"))


@pytest.mark.django_db
class TestSupplierPayment:
    def test_partial_then_full_payment(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        bank = _bank()
        p1 = svc.pay_supplier(
            actor=manager_emp,
            supplier=invoice.supplier,
            bank_account=bank,
            payment_date=TODAY(),
            allocations={invoice.pk: "300.00"},
        )
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PARTIALLY_PAID and invoice.outstanding == Decimal("1000.00")
        assert p1.voucher.source == VoucherSource.SUPPLIER_PAYMENT and p1.number.startswith("SP-")
        svc.pay_supplier(
            actor=manager_emp,
            supplier=invoice.supplier,
            bank_account=bank,
            payment_date=TODAY(),
            allocations={invoice.pk: "1000.00"},
        )
        invoice.refresh_from_db()
        assert invoice.status == InvoiceStatus.PAID and invoice.outstanding == 0
        assert gl.account(gl.PAYABLE).balance() == 0
        assert bank.balance() == Decimal("-1300.00")  # money left the bank

    def test_overpayment_refused_and_nothing_posted(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(BusinessRuleError, match="more than"):
            svc.pay_supplier(
                actor=manager_emp,
                supplier=invoice.supplier,
                bank_account=_bank(),
                payment_date=TODAY(),
                allocations={invoice.pk: "1300.01"},
            )
        assert not Voucher.objects.filter(source=VoucherSource.SUPPLIER_PAYMENT).exists()

    def test_other_suppliers_invoice_refused(self, bought, manager_emp, make_supplier):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(BusinessRuleError, match="another supplier"):
            svc.pay_supplier(
                actor=manager_emp,
                supplier=make_supplier(),
                bank_account=_bank(),
                payment_date=TODAY(),
                allocations={invoice.pk: "1"},
            )

    def test_must_pay_from_bank_or_cash(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(BusinessRuleError, match="bank or cash"):
            svc.pay_supplier(
                actor=manager_emp,
                supplier=invoice.supplier,
                bank_account=gl.account(gl.CAPITAL),
                payment_date=TODAY(),
                allocations={invoice.pk: "1"},
            )

    def test_zero_payment_refused(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(BusinessRuleError, match="at least one"):
            svc.pay_supplier(
                actor=manager_emp,
                supplier=invoice.supplier,
                bank_account=_bank(),
                payment_date=TODAY(),
                allocations={invoice.pk: "0"},
            )

    def test_staff_cannot_pay(self, bought, manager_emp, staff_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        with pytest.raises(PermissionDenied):
            svc.pay_supplier(
                actor=staff_emp,
                supplier=invoice.supplier,
                bank_account=_bank(),
                payment_date=TODAY(),
                allocations={invoice.pk: "1"},
            )

    def test_trial_balance_still_balances(self, bought, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        svc.pay_supplier(
            actor=manager_emp,
            supplier=invoice.supplier,
            bank_account=_bank(),
            payment_date=TODAY(),
            allocations={invoice.pk: "500"},
        )
        rows = gl.trial_balance(TODAY())
        assert sum(r["debit"] for r in rows) == sum(r["credit"] for r in rows) > 0


@pytest.mark.django_db
class TestScreens:
    def test_full_flow_through_the_screens(
        self, client_for, make_product, make_supplier, staff_emp, manager_emp, admin_emp
    ):
        a, b = make_product(), make_product()

        # client_for re-logs one test client, so log in again before each person's step.
        def staff():
            return client_for(staff_emp)

        def manager():
            return client_for(manager_emp)

        r = staff().post(
            reverse("purchasing:pr_create"),
            {
                "department": "Hatchery",
                "purpose": "Vaccines",
                "needed_by": "",
                "lines-TOTAL_FORMS": "2",
                "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1",
                "lines-MAX_NUM_FORMS": "1000",
                "lines-0-product": a.pk,
                "lines-0-quantity": "5",
                "lines-1-product": b.pk,
                "lines-1-quantity": "2",
            },
        )
        pr = svc.PurchaseRequisition.objects.get()
        assert r.status_code == 302 and r.url == reverse("purchasing:pr_detail", args=[pr.pk])
        for login, name in ((staff, "pr_submit"), (manager, "pr_approve"), (staff, "cs_create")):
            assert login().post(reverse(f"purchasing:{name}", args=[pr.pk])).status_code == 302
        cs = ComparativeStatement.objects.get()
        supplier = make_supplier()
        lines = list(pr.lines.all())
        r = staff().post(
            reverse("purchasing:cs_quote", args=[cs.pk]),
            {
                "supplier": supplier.pk,
                "reference": "Q-77",
                "delivery_days": "3",
                f"price_{lines[0].pk}": "10",
                f"price_{lines[1].pk}": "25",
            },
        )
        assert r.status_code == 302
        html = manager().get(reverse("purchasing:cs_detail", args=[cs.pk])).content.decode()
        assert supplier.name in html and "100.00" in html  # 5×10 + 2×25
        r = manager().post(reverse("purchasing:cs_choose", args=[cs.pk]), {"quotation": cs.quotations.get().pk})
        cs.refresh_from_db()
        assert r.status_code == 302 and r.url == reverse("purchasing:po_detail", args=[cs.purchase_order.pk])
        po = cs.purchase_order
        po_svc.submit_po(actor=manager_emp, po=po)
        po_svc.approve_po(actor=admin_emp, po=po)
        receipt = po_svc.receive_goods(
            actor=staff_emp,
            po=po,
            quantities={line.pk: line.quantity_ordered for line in po.lines.all()},
            received_date=TODAY(),
        )
        assert (
            "Enter supplier invoice"
            in manager().get(reverse("purchasing:grn_detail", args=[receipt.pk])).content.decode()
        )
        r = manager().post(
            reverse("purchasing:pi_create", args=[receipt.pk]),
            {
                "supplier_invoice_no": "B-1",
                "invoice_date": TODAY().isoformat(),
                "due_date": TODAY().isoformat(),
                "amount": "100.00",
            },
        )
        invoice = PurchaseInvoice.objects.get()
        assert r.status_code == 302 and invoice.amount == Decimal("100.00")
        r = manager().post(
            reverse("purchasing:sp_create", args=[supplier.pk]),
            {
                "bank_account": _bank().pk,
                "payment_date": TODAY().isoformat(),
                "reference": "CHQ-1",
                f"pay_{invoice.pk}": "100.00",
            },
        )
        invoice.refresh_from_db()
        assert r.status_code == 302 and invoice.status == InvoiceStatus.PAID

    def test_wrong_invoice_total_shows_error(self, bought, client_for, manager_emp):
        _, receipt = bought
        r = client_for(manager_emp).post(
            reverse("purchasing:pi_create", args=[receipt.pk]),
            {
                "supplier_invoice_no": "B-1",
                "invoice_date": TODAY().isoformat(),
                "due_date": TODAY().isoformat(),
                "amount": "1.00",
            },
            follow=True,
        )
        assert "does not match" in r.content.decode() and not PurchaseInvoice.objects.exists()

    def test_overpay_form_error(self, bought, client_for, manager_emp):
        _, receipt = bought
        invoice = _invoice(manager_emp, receipt)
        r = client_for(manager_emp).post(
            reverse("purchasing:sp_create", args=[invoice.supplier_id]),
            {"bank_account": _bank().pk, "payment_date": TODAY().isoformat(), f"pay_{invoice.pk}": "5000"},
        )
        assert r.status_code == 200 and "less than or equal to" in r.content.decode()

    def test_lists_render(self, bought, client_for, manager_emp):
        client = client_for(manager_emp)
        for name in ("pr_list", "cs_list", "pi_list", "sp_list"):
            assert client.get(reverse(f"purchasing:{name}")).status_code == 200

    def test_staff_refused_invoices_and_payments(self, client_for, staff_emp):
        client = client_for(staff_emp)
        assert client.get(reverse("purchasing:pi_list")).status_code == 403
        assert client.get(reverse("purchasing:sp_list")).status_code == 403
        assert client.get(reverse("purchasing:pr_list")).status_code == 200
