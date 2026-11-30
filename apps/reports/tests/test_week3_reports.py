"""Week 3 reports: profit & loss, balance sheet, distribution, transport costs and expiring papers."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock, issue_stock
from apps.reports.framework import REPORTS
from apps.transport import services as transport
from apps.transport.models import Vehicle, VehicleType

TODAY = timezone.localdate


def _run(key, user, **filters):
    report = REPORTS[key]
    merged = {**report.default_filters(), **filters}
    rows = list(report.queryset(merged, user))
    return [report.row(r) for r in rows], {t.label: t.value for t in report.totals(rows, merged, user)}


@pytest.fixture
def books(make_product, admin_emp, manager_emp):
    """Opening stock 100 × 10.00 (Dr Inventory / Cr Capital), 30 issued for internal use (an expense)."""
    product = make_product()
    adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=100, reason=Reason.OPENING_BALANCE)
    issue_stock(actor=admin_emp, product=product, quantity=30, reason=Reason.INTERNAL_USE)
    gl.ensure_chart()
    vtype = VehicleType.objects.create(code="VAN", name="Van")
    until = TODAY() + timedelta(days=200)
    vehicle = Vehicle.objects.create(
        registration_no="REPORT-1",
        vehicle_type=vtype,
        capacity_kg=1000,
        fitness_expiry=until,
        tax_token_expiry=until,
        insurance_expiry=TODAY() + timedelta(days=5),
        route_permit_expiry=until,
    )
    transport.record_expense(
        actor=manager_emp,
        vehicle=vehicle,
        expense_date=TODAY(),
        category="FUEL",
        amount="200",
        paid_from=Account.objects.get(code=gl.CASH),
    )
    return vehicle


@pytest.mark.django_db
class TestFinancialStatements:
    def test_profit_and_loss(self, books, admin_emp):
        rows, totals = _run("profit_loss", admin_emp)
        assert totals["Income"] == 0 and totals["Expenses"] == Decimal("500.00")  # 300 consumption + 200 fuel
        assert totals["Net loss"] == Decimal("-500.00")
        assert {r["code"] for r in rows} == {gl.CONSUMPTION, gl.TRANSPORT_COSTS}

    def test_balance_sheet_balances_with_the_unclosed_result(self, books, admin_emp):
        rows, totals = _run("balance_sheet", admin_emp)
        assert totals["Assets"] == totals["Liabilities + equity"]
        assert totals["Difference — balanced"] == 0
        unclosed = next(r for r in rows if r["account"] == "Profit / loss not yet closed")
        assert unclosed["amount"] == Decimal("-500.00")

    def test_period_filter(self, books, admin_emp):
        _, totals = _run(
            "profit_loss", admin_emp, date_from=TODAY() + timedelta(days=1), date_to=TODAY() + timedelta(days=2)
        )
        assert totals["Expenses"] == 0


@pytest.mark.django_db
class TestTransportReports:
    def test_cost_per_vehicle(self, books, admin_emp):
        rows, totals = _run("transport_costs", admin_emp)
        assert [r["vehicle"] for r in rows] == ["REPORT-1"]
        assert rows[0]["expenses"] == Decimal("200.00") and totals["Total transport cost"] == Decimal("200.00")

    def test_papers_expiring(self, books, staff_emp):
        rows, totals = _run("transport_papers", staff_emp, days=30)
        assert [(r["what"], r["paper"]) for r in rows] == [("REPORT-1", "Insurance")]
        assert totals["Expiring soon"] == 1 and totals["Expired"] == 0
        rows, _ = _run("transport_papers", staff_emp, days=1)
        assert rows == []

    def test_pages_and_exports(self, books, client_for, manager_emp, staff_emp):
        client = client_for(manager_emp)
        for key in ("profit_loss", "balance_sheet", "distribution", "transport_costs", "transport_papers"):
            assert client.get(reverse(f"reports:{key}")).status_code == 200, key
            export = client.get(reverse(f"reports:{key}_export"))
            assert export.status_code == 200 and export["Content-Type"].startswith("text/csv"), key
        staff_page = client_for(staff_emp).get(reverse("reports:transport_reports")).content.decode()
        assert "Papers and licences expiring" in staff_page and "Transport cost per vehicle" not in staff_page
