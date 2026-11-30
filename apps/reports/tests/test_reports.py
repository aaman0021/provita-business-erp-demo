"""Phase 3 reports: figures, filters, permissions and the CSV export (plan §5.6)."""

import csv
from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import Action, ActivityLog
from apps.audit.services import log_activity
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock, issue_stock
from apps.reports.framework import MAX_EXPORT_ROWS, safe_cell


@pytest.fixture
def stock(admin_emp):
    def _stock(product, quantity):
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=quantity, reason=Reason.OPENING_BALANCE)
        product.refresh_from_db()
        return product

    return _stock


def _html(client, name, **params):
    response = client.get(reverse(f"reports:{name}"), params)
    assert response.status_code == 200
    return response.content.decode()


def _csv(response) -> list[list[str]]:
    body = response.content.decode("utf-8")
    assert body.startswith("\ufeff")  # BOM so Excel shows ৳ and Bengali names correctly
    return list(csv.reader(StringIO(body[1:])))


# --- Figures ------------------------------------------------------------------------------------


@pytest.mark.django_db
class TestLowStock:
    def test_lists_low_and_out_but_not_healthy_stock(self, client_for, staff_emp, make_product, stock):
        low = stock(make_product(sku="LOW-1", reorder_level=10), 4)
        out = make_product(sku="OUT-1", reorder_level=5)
        stock(make_product(sku="OK-1", reorder_level=5), 50)
        html = _html(client_for(staff_emp), "low_stock")
        assert "LOW-1" in html and "OUT-1" in html and "OK-1" not in html
        assert low.stock_status == "LOW" and out.quantity_on_hand == 0

    def test_needed_quantity_and_level_filter(self, client_for, staff_emp, make_product, stock):
        stock(make_product(sku="LOW-2", reorder_level=10), 4)
        make_product(sku="OUT-2", reorder_level=5)
        client = client_for(staff_emp)
        rows = _csv(client.get(reverse("reports:low_stock_export"), {"level": "OUT"}))
        assert [r[0] for r in rows[1:]] == ["OUT-2"]
        rows = _csv(client.get(reverse("reports:low_stock_export"), {"level": "LOW"}))
        header, (row,) = rows[0], rows[1:]
        assert row[header.index("Needed")] == "6"

    def test_inactive_products_are_left_out(self, client_for, staff_emp, make_product):
        make_product(sku="GONE-1", reorder_level=5, is_active=False)
        assert "GONE-1" not in _html(client_for(staff_emp), "low_stock")


@pytest.mark.django_db
class TestMovements:
    def test_totals_in_out_and_net(self, client_for, staff_emp, admin_emp, make_product, stock):
        product = stock(make_product(sku="MOV-1"), 100)
        issue_stock(actor=admin_emp, product=product, quantity=30, reason=Reason.INTERNAL_USE)
        rows = _csv(
            client_for(staff_emp).get(
                reverse("reports:movements_export"),
                {
                    "date_from": timezone.localdate().isoformat(),
                    "date_to": timezone.localdate().isoformat(),
                    "q": "MOV-1",
                },
            )
        )
        quantities = sorted(int(r[rows[0].index("Quantity")]) for r in rows[1:])
        assert quantities == [-30, 100]  # negative numbers are data, not formulas
        html = _html(client_for(staff_emp), "movements", q="MOV-1")
        assert "Units in" in html and "Net change" in html and ">70<" in html.replace(" ", "")

    def test_defaults_to_the_last_30_days(self, client_for, staff_emp):
        html = _html(client_for(staff_emp), "movements")
        start = (timezone.localdate() - timedelta(days=29)).isoformat()
        assert f'value="{start}"' in html

    @pytest.mark.parametrize(
        "date_from, date_to, message",
        [("2026-01-10", "2026-01-01", "on or before"), ("2024-01-01", "2026-01-01", "at most 366 days")],
    )
    def test_bad_date_ranges_show_an_error_and_no_data(self, client_for, staff_emp, date_from, date_to, message):
        html = _html(client_for(staff_emp), "movements", date_from=date_from, date_to=date_to)
        assert message in html and "Correct the filters" in html


@pytest.mark.django_db
class TestValuationAndPurchases:
    def test_valuation_total_is_cost_times_quantity(self, client_for, manager_emp, make_product, stock):
        stock(make_product(sku="VAL-1", cost_price=Decimal("12.50")), 10)
        stock(make_product(sku="VAL-2", cost_price=Decimal("2.00")), 3)
        rows = _csv(client_for(manager_emp).get(reverse("reports:valuation_export")))
        values = {r[1]: Decimal(r[rows[0].index("Value")]) for r in rows[1:]}
        assert values == {"VAL-1": Decimal("125.00"), "VAL-2": Decimal("6.00")}

    def test_purchase_summary_ordered_received_outstanding(
        self, client_for, manager_emp, staff_emp, make_supplier, make_product
    ):
        from apps.purchasing import services as po

        supplier = make_supplier(code="SUP-R1")
        order = po.create_po(
            actor=staff_emp,
            supplier=supplier,
            order_date=timezone.localdate(),
            lines=[{"product": make_product(), "quantity": 10, "unit_cost": Decimal("5.00")}],
        )
        po.submit_po(actor=staff_emp, po=order)
        po.approve_po(actor=manager_emp, po=order)
        po.receive_goods(
            actor=staff_emp, po=order, quantities={order.lines.get().pk: 4}, received_date=timezone.localdate()
        )
        po.create_po(  # a draft: not part of the default (committed) view
            actor=staff_emp,
            supplier=supplier,
            order_date=timezone.localdate(),
            lines=[{"product": make_product(), "quantity": 99, "unit_cost": Decimal("1.00")}],
        )
        rows = _csv(client_for(manager_emp).get(reverse("reports:purchases_export")))
        header, (row,) = rows[0], rows[1:]
        assert row[header.index("Orders")] == "1"
        assert Decimal(row[header.index("Ordered value")]) == Decimal("50.00")
        assert Decimal(row[header.index("Received value")]) == Decimal("20.00")
        assert Decimal(row[header.index("Outstanding (open orders)")]) == Decimal("30.00")


# --- Who may see what -------------------------------------------------------------------------------


@pytest.mark.django_db
class TestReportAccess:
    @pytest.mark.parametrize("name", ["valuation", "purchases", "activity"])
    def test_staff_cannot_open_management_reports(self, client_for, staff_emp, name):
        client = client_for(staff_emp)
        assert client.get(reverse(f"reports:{name}")).status_code == 403
        assert client.get(reverse(f"reports:{name}_export")).status_code == 403

    @pytest.mark.parametrize("role", [Role.HR_OFFICER, Role.EMPLOYEE])
    def test_new_roles_get_no_reports(self, client_for, make_employee, role):
        client = client_for(make_employee(role=role))
        for name in ("low_stock", "movements"):
            assert client.get(reverse(f"reports:{name}")).status_code == 403

    def test_reports_module_shows_only_permitted_reports(self, client_for, staff_emp):
        client = client_for(staff_emp)
        html = client.get(reverse("core:module", args=["reports"])).content.decode()
        assert reverse("reports:inventory_reports") in html and reverse("reports:purchases") not in html
        page = client.get(reverse("reports:inventory_reports")).content.decode()
        assert reverse("reports:low_stock") in page and reverse("reports:movements") in page
        assert reverse("reports:valuation") not in page  # finance report hidden from staff

    def test_manager_activity_log_hides_security_and_hr_entries(self, client_for, manager_emp, admin_emp, staff_emp):
        log_activity(actor=staff_emp, action=Action.LOGIN, entity=staff_emp)
        log_activity(
            actor=admin_emp, action=Action.ROLE_CHANGE, entity=staff_emp, changes={"role": ["STAFF", "MANAGER"]}
        )
        log_activity(
            actor=admin_emp, action=Action.UPDATE, entity=staff_emp.employee_record, changes={"phone": ["", "1"]}
        )
        log_activity(
            actor=admin_emp, action=Action.UPDATE, entity_repr="Business record XYZ", changes={"name": ["a", "b"]}
        )
        manager_rows = _csv(client_for(manager_emp).get(reverse("reports:activity_export")))
        admin_rows = _csv(client_for(admin_emp).get(reverse("reports:activity_export")))
        manager_actions = {r[2] for r in manager_rows[1:]}
        assert "Business record XYZ" in {r[4] for r in manager_rows[1:]}
        assert not manager_actions & {"Login", "Role change"}
        assert not {r[3] for r in manager_rows[1:]} & {"User", "Employee"}
        assert {"Login", "Role change"} <= {r[2] for r in admin_rows[1:]}


# --- CSV export -----------------------------------------------------------------------------------


@pytest.mark.django_db
class TestCsvExport:
    def test_formula_like_text_is_defused(self, client_for, manager_emp, make_product, stock):
        stock(make_product(sku="CSV-1", name='=HYPERLINK("http://evil.example","click")', cost_price=Decimal("1")), 1)
        rows = _csv(client_for(manager_emp).get(reverse("reports:valuation_export")))
        names = [r[rows[0].index("Product")] for r in rows[1:]]
        assert names == ['\'=HYPERLINK("http://evil.example","click")']

    def test_export_is_logged_with_report_filters_and_row_count(self, client_for, staff_emp, make_product):
        make_product(sku="LOG-1", reorder_level=3)
        response = client_for(staff_emp).get(reverse("reports:low_stock_export"), {"level": "OUT"})
        assert response["Content-Type"].startswith("text/csv")
        assert 'attachment; filename="low_stock_' in response["Content-Disposition"]
        entry = ActivityLog.objects.get(action=Action.EXPORT)
        assert entry.actor == staff_emp and entry.entity_repr == "Report: Low stock"
        assert entry.changes == {"report": "low_stock", "rows": 1, "level": "OUT"}

    def test_export_contains_every_row_not_just_one_page(self, client_for, staff_emp, make_product):
        for n in range(30):
            make_product(sku=f"PG-{n:02d}", reorder_level=1)
        response = client_for(staff_emp).get(reverse("reports:low_stock_export"))
        assert len(_csv(response)) == 31  # header + 30 (the screen shows 25 per page)

    def test_invalid_filters_are_not_exported(self, client_for, staff_emp):
        response = client_for(staff_emp).get(
            reverse("reports:movements_export"), {"date_from": "2026-02-01", "date_to": "2026-01-01"}
        )
        assert response.status_code == 302 and not ActivityLog.objects.filter(action=Action.EXPORT).exists()

    @pytest.mark.parametrize(
        "value, expected",
        [
            ("=1+2", "'=1+2"),
            ("+44", "'+44"),
            ("-SUM(A1)", "'-SUM(A1)"),
            ("@cmd", "'@cmd"),
            ("plain text", "plain text"),
            (-5, -5),
            (Decimal("-1.50"), Decimal("-1.50")),
            (None, ""),
            (True, "Yes"),
        ],
    )
    def test_safe_cell(self, value, expected):
        assert safe_cell(value) == expected

    def test_export_has_a_row_limit(self):
        assert MAX_EXPORT_ROWS == 50_000
