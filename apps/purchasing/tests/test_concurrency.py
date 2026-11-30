"""Two people acting on the same purchase order at the same moment (EC-02, EC-03, EC-04)."""

import pytest
from django.utils import timezone

from apps.inventory.tests.test_concurrency import run_in_parallel
from apps.purchasing import services
from apps.purchasing.models import POStatus, PurchaseOrder
from apps.purchasing.services import InvalidTransitionError


@pytest.mark.django_db(transaction=True)
def test_two_managers_approve_at_once(make_employee, make_po):
    staff = make_employee()
    m1, m2 = make_employee(role="MANAGER"), make_employee(role="MANAGER")
    po = make_po(staff, steps=["submit"])

    results = run_in_parallel(
        lambda: services.approve_po(actor=m1, po=po),
        lambda: services.approve_po(actor=m2, po=po),
    )
    assert sorted(results) == sorted(["ok", InvalidTransitionError.__name__])
    assert PurchaseOrder.objects.get(pk=po.pk).status == POStatus.APPROVED


@pytest.mark.django_db(transaction=True)
def test_receive_and_cancel_race(make_employee, make_po):
    """Either the receipt or the cancellation wins — never both."""
    staff, manager, other = make_employee(), make_employee(role="MANAGER"), make_employee(role="MANAGER")
    po = make_po(staff, quantities=(10,), steps=["submit", "approve"], approver=other)
    line_id = po.lines.get().pk

    results = run_in_parallel(
        lambda: services.receive_goods(
            actor=staff, po=po, quantities={line_id: 10}, received_date=timezone.localdate()
        ),
        lambda: services.cancel_po(actor=manager, po=po, reason="Changed plans"),
    )
    assert results.count("ok") == 1
    po.refresh_from_db()
    if po.status == POStatus.RECEIVED:
        assert po.lines.get().product.quantity_on_hand == 10
    else:
        assert po.status == POStatus.CANCELLED
        assert po.lines.get().product.quantity_on_hand == 0


@pytest.mark.django_db(transaction=True)
def test_double_click_on_receive_cannot_over_receive(make_employee, make_po):
    """EC-02: the same full receipt posted twice at once — the second is refused."""
    staff, manager = make_employee(), make_employee(role="MANAGER")
    po = make_po(staff, quantities=(8,), steps=["submit", "approve"], approver=manager)
    line_id = po.lines.get().pk

    def post():
        services.receive_goods(actor=staff, po=po, quantities={line_id: 8}, received_date=timezone.localdate())

    results = run_in_parallel(post, post)
    assert results.count("ok") == 1
    po.refresh_from_db()
    assert po.lines.get().quantity_received == 8
    assert po.lines.get().product.quantity_on_hand == 8
