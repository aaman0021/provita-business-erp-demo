"""Exploratory session helper (charters EXP-01 … EXP-05, docs/07-qa-strategy.md §6).

Runs against the *development* server with the demo data (http://127.0.0.1:8001) in a real browser. Every
probe is an attack or an odd input that must be refused, so the demo data is not changed; record counts are
compared before and after to prove it. Not part of the pytest suite (it needs the running dev server):

    python tests/exploratory/probe_session.py
"""

import json
import os
import sys

import django
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
django.setup()

from apps.accounting.models import Voucher  # noqa: E402
from apps.sales.models import DeliveryOrder, MoneyReceipt, SalesInvoice, SalesOrder  # noqa: E402
from apps.support.models import Ticket  # noqa: E402

BASE = "http://127.0.0.1:8001"
PASSWORD = os.environ["DEFAULT_EMPLOYEE_PASSWORD"]  # the demo accounts' password, from .env
results = []


def counts():
    return {
        "sales orders": SalesOrder.objects.count(),
        "delivery orders": DeliveryOrder.objects.count(),
        "money receipts": MoneyReceipt.objects.count(),
        "vouchers": Voucher.objects.count(),
        "tickets": Ticket.objects.count(),
        "order statuses": sorted(SalesOrder.objects.values_list("number", "status")),
        "invoice received": [str(i.received_amount) for i in SalesInvoice.objects.order_by("pk")],
    }


def record(charter, probe, expected, actual, ok):
    results.append({"charter": charter, "probe": probe, "expected": expected, "actual": actual, "ok": bool(ok)})
    print(("PASS " if ok else "FAIL ") + f"{charter} {probe}: {actual}")


def login(browser, employee_id, viewport=None):
    context = browser.new_context(viewport=viewport or {"width": 1366, "height": 768})
    page = context.new_page()
    page.goto(f"{BASE}/accounts/login/")
    page.fill("input[name=username]", employee_id)
    page.fill("input[name=password]", PASSWORD)
    page.get_by_role("button", name="Log in").click()
    page.wait_for_load_state()
    return page


def post(page, path, data):
    """POST like a tampered form: real session cookie and a valid CSRF token, any values we like."""
    token = next(c["value"] for c in page.context.cookies() if c["name"] == "csrftoken")
    return page.request.post(
        f"{BASE}{path}",
        form={"csrfmiddlewaretoken": token, **data},
        headers={"Referer": f"{BASE}{path}"},
        max_redirects=0,
    )


def main():
    before = counts()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        staff = login(browser, "PG-0003")
        manager = login(browser, "PG-0002")
        so_draft = SalesOrder.objects.get(number="SO-2026-00003")
        so_submitted = SalesOrder.objects.get(number="SO-2026-00002")
        so_dispatched = SalesOrder.objects.get(number="SO-2026-00001")
        so_doc = SalesOrder.objects.get(number="SO-2026-00004")
        invoice = SalesInvoice.objects.first()

        # EXP-03 — privilege: staff tries manager features through URLs and hand-made POSTs
        for path, data in [
            (f"/sales/orders/{so_submitted.pk}/approve/", {}),
            (
                f"/sales/invoices/{invoice.pk}/receipt/",
                {"amount": "1", "bank_account": "1", "receipt_date": "2026-11-19"},
            ),
            ("/transport/expenses/new/", {"vehicle": "1", "category": "FUEL", "amount": "1"}),
            ("/distribution/vehicles/", {}),
        ]:
            r = post(staff, path, data) if data or "approve" in path else staff.request.get(f"{BASE}{path}")
            record(
                "EXP-03",
                f"STAFF {'POST' if data or 'approve' in path else 'GET'} {path}",
                "403",
                r.status,
                r.status == 403,
            )
        r = staff.request.get(f"{BASE}/accounting/vouchers/new/")
        record("EXP-03", "STAFF GET /accounting/vouchers/new/", "403", r.status, r.status == 403)
        r = staff.request.get(f"{BASE}/sales/orders/{so_draft.pk + 1000}/")
        record("EXP-03", "STAFF GET a non-existent order id", "404", r.status, r.status == 404)

        # EXP-01 — data integrity: tampered quantities on a delivery (approved DOC order, 3,000 chicks)
        line = so_doc.lines.get()
        for qty in ("999999", "-5", "3001", "abc"):
            r = post(
                staff, f"/sales/orders/{so_doc.pk}/deliver/", {"delivery_date": "2026-11-19", f"qty_{line.pk}": qty}
            )
            refused = r.status == 200 and DeliveryOrder.objects.filter(sales_order=so_doc).count() == 0
            record(
                "EXP-01",
                f"deliver qty={qty} on {so_doc.number}",
                "form error, nothing dispatched",
                f"HTTP {r.status}, deliveries={DeliveryOrder.objects.filter(sales_order=so_doc).count()}",
                refused,
            )

        # EXP-02 — state: actions in the wrong state, money over the limit
        r = post(manager, f"/sales/orders/{so_dispatched.pk}/approve/", {})
        so_dispatched.refresh_from_db()
        record(
            "EXP-02",
            f"approve already delivered {so_dispatched.number}",
            "refused, status unchanged",
            f"HTTP {r.status}, status={so_dispatched.status}",
            r.status == 302 and so_dispatched.status == "DISPATCHED",
        )
        r = post(manager, f"/sales/orders/{so_draft.pk}/approve/", {})
        so_draft.refresh_from_db()
        record(
            "EXP-02",
            f"approve a draft {so_draft.number}",
            "refused, still draft",
            f"HTTP {r.status}, status={so_draft.status}",
            so_draft.status == "DRAFT",
        )
        over = invoice.outstanding + 1
        r = post(
            manager,
            f"/sales/invoices/{invoice.pk}/receipt/",
            {"bank_account": "1", "receipt_date": "2026-11-19", "amount": str(over)},
        )
        record(
            "EXP-02",
            f"receive {over} on {invoice.number} (more than due)",
            "refused, no receipt",
            f"HTTP {r.status}, receipts={MoneyReceipt.objects.filter(invoice=invoice).count()}",
            MoneyReceipt.objects.filter(invoice=invoice).count() == 1,
        )

        # EXP-04 — odd input
        page = manager
        for label, q in [
            ("Bengali text", "রহমান পোল্ট্রি"),
            ("5,000 characters", "x" * 5000),
            ("script tag", "<script>window.__x=1</script>"),
        ]:
            response = page.goto(f"{BASE}/sales/customer/?q={q}")
            safe = page.evaluate("window.__x === undefined")
            record(
                "EXP-04",
                f"customer search with {label}",
                "200, nothing executed",
                f"HTTP {response.status}, script ran={not safe}",
                response.status == 200 and safe,
            )
        r = post(
            manager,
            "/support/tickets/new/",
            {"title": "T" * 151, "category": "OTHER", "priority": "LOW", "description": "x"},
        )
        record(
            "EXP-04",
            "ticket title of 151 characters",
            "form error, no ticket",
            f"HTTP {r.status}, tickets={Ticket.objects.count()}",
            r.status == 200 and Ticket.objects.count() == before["tickets"],
        )
        for qty in ("1e3", "-1", "0", "1000001"):
            r = post(
                staff,
                "/sales/orders/new/",
                {
                    "customer": str(so_draft.customer_id),
                    "order_date": "2026-11-19",
                    "warehouse": "",
                    "notes": "",
                    "lines-TOTAL_FORMS": "1",
                    "lines-INITIAL_FORMS": "0",
                    "lines-MIN_NUM_FORMS": "1",
                    "lines-MAX_NUM_FORMS": "1000",
                    "lines-0-product": str(so_draft.lines.first().product_id),
                    "lines-0-quantity": qty,
                },
            )
            record(
                "EXP-04",
                f"sales order quantity {qty!r}",
                "form error, no order",
                f"HTTP {r.status}, orders={SalesOrder.objects.count()}",
                r.status == 200 and SalesOrder.objects.count() == before["sales orders"],
            )

        # EXP-05 — reports with odd date ranges
        page.goto(f"{BASE}/reports/profit-loss/?date_from=2026-12-31&date_to=2026-01-01")
        record(
            "EXP-05",
            "P&L with start after end",
            "message, no figures",
            "message shown" if "start date must be on or before" in page.content() else "no message",
            "start date must be on or before" in page.content(),
        )
        page.goto(f"{BASE}/reports/sales/?date_from=2030-01-01&date_to=2030-01-31&group_by=item")
        record(
            "EXP-05",
            "sales report for an empty future month",
            "empty table, 200",
            "rendered",
            "Sales report" in page.content(),
        )
        r = page.request.get(f"{BASE}/reports/profit-loss/export/?date_from=2026-12-31&date_to=2026-01-01")
        record(
            "EXP-05",
            "CSV export with invalid range",
            "not exported",
            f"HTTP {r.status} {r.headers.get('content-type')}",
            not (r.headers.get("content-type") or "").startswith("text/csv"),
        )
        browser.close()

    after = counts()
    record(
        "ALL",
        "demo data unchanged by the session",
        "identical counts and statuses",
        "unchanged" if after == before else json.dumps({"before": before, "after": after}, default=str),
        after == before,
    )
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)} of {len(results)} probes behaved as expected")
    with open(os.path.join(os.path.dirname(__file__), "last_session.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
