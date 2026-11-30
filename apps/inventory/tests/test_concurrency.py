"""Two people moving the same stock at the same moment (EC-01, SEC-17).

These tests use real database transactions in separate threads, so they need PostgreSQL row locks
(SELECT ... FOR UPDATE). They would not be meaningful on SQLite.
"""

import threading

import pytest
from django.db import connection

from apps.catalog.models import Product
from apps.inventory.models import Reason, StockMovement
from apps.inventory.services import InsufficientStockError, adjust_stock, issue_stock


def run_in_parallel(*jobs):
    """Start every job at the same time; return a list of 'ok' or the exception class name."""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def runner(index, job):
        try:
            barrier.wait()
            job()
            results[index] = "ok"
        except Exception as exc:  # noqa: BLE001 — we want to record any failure
            results[index] = type(exc).__name__
        finally:
            connection.close()

    threads = [threading.Thread(target=runner, args=(i, job)) for i, job in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


@pytest.mark.django_db(transaction=True)
def test_two_people_issue_the_last_units_at_once(make_employee, make_product):
    """Only one of two simultaneous issues of the last 5 units may succeed."""
    alice, bob = make_employee(), make_employee()
    product = make_product()
    adjust_stock(actor=alice, product=product, direction="IN", quantity=5, reason=Reason.OPENING_BALANCE)

    results = run_in_parallel(
        lambda: issue_stock(actor=alice, product=product, quantity=5, reason=Reason.DISPATCH),
        lambda: issue_stock(actor=bob, product=product, quantity=5, reason=Reason.DISPATCH),
    )

    assert sorted(results) == sorted(["ok", InsufficientStockError.__name__])
    product.refresh_from_db()
    assert product.quantity_on_hand == 0
    assert StockMovement.objects.filter(product=product).count() == 2  # opening + one issue


@pytest.mark.django_db(transaction=True)
def test_many_parallel_small_issues_add_up_exactly(make_employee, make_product):
    """Ten parallel issues of 3 units from 20 in stock: exactly six succeed, balance ends at 2."""
    staff = make_employee()
    product = make_product()
    adjust_stock(actor=staff, product=product, direction="IN", quantity=20, reason=Reason.OPENING_BALANCE)

    results = run_in_parallel(
        *[lambda: issue_stock(actor=staff, product=product, quantity=3, reason=Reason.DISPATCH) for _ in range(10)]
    )

    assert results.count("ok") == 6
    assert results.count(InsufficientStockError.__name__) == 4
    product = Product.objects.get(pk=product.pk)
    assert product.quantity_on_hand == 2
    balances = list(
        StockMovement.objects.filter(product=product).order_by("id").values_list("balance_after", flat=True)
    )
    assert balances == [20, 17, 14, 11, 8, 5, 2]  # every balance follows the previous one exactly
