from decimal import Decimal

import pytest
from django.utils import timezone

from apps.purchasing import services


@pytest.fixture
def make_po(make_supplier, make_product):
    """Create a draft PO (2 lines by default) and optionally walk it through workflow steps."""

    def _make(creator, *, supplier=None, products=None, quantities=(10, 5), steps=(), approver=None):
        supplier = supplier or make_supplier()
        products = products or [make_product() for _ in quantities]
        po = services.create_po(
            actor=creator,
            supplier=supplier,
            order_date=timezone.localdate(),
            lines=[
                {"product": p, "quantity": q, "unit_cost": Decimal("10.00")}
                for p, q in zip(products, quantities, strict=True)
            ],
        )
        for step in steps:
            if step == "submit":
                services.submit_po(actor=creator, po=po)
            elif step == "approve":
                services.approve_po(actor=approver, po=po)
            elif step == "reject":
                services.reject_po(actor=approver, po=po, reason="Too expensive")
        po.refresh_from_db()
        return po

    return _make


def receive_all(actor, po, fraction=1):
    """Receive `fraction` (1 = everything outstanding, 0.5 = half) of every line."""
    qty = {line.pk: int(line.outstanding * fraction) for line in po.lines.all()}
    return services.receive_goods(actor=actor, po=po, quantities=qty, received_date=timezone.localdate())
