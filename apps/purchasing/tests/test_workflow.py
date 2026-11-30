"""PO state machine (WF-6): every action tried from every state, plus the business rules."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.models import Action, ActivityLog
from apps.catalog import services as catalog_services
from apps.catalog.models import Product
from apps.core.exceptions import BusinessRuleError
from apps.inventory.models import MovementType, Reason, StockMovement
from apps.inventory.services import check_stock_integrity
from apps.purchasing import services
from apps.purchasing.models import GoodsReceiptLine, POStatus, PurchaseOrder, PurchaseOrderLine
from apps.purchasing.services import TRANSITIONS, InvalidTransitionError
from apps.suppliers import services as supplier_services

from .conftest import receive_all

S = POStatus


def run_action(action, actor, po):
    """Call the service for `action` with sensible arguments."""
    if action == "edit":
        line = po.lines.select_related("product").first()
        return services.update_po(
            actor=actor,
            po=po,
            supplier=po.supplier,
            order_date=po.order_date,
            lines=[{"product": line.product, "quantity": 1, "unit_cost": Decimal("1")}],
        )
    if action == "delete":
        return services.delete_draft(actor=actor, po=po)
    if action == "receive":
        line = po.lines.first()
        return services.receive_goods(actor=actor, po=po, quantities={line.pk: 1}, received_date=timezone.localdate())
    if action in ("reject", "cancel", "close"):
        return getattr(services, f"{action}_po")(actor=actor, po=po, reason="Test reason")
    return getattr(services, f"{action}_po")(actor=actor, po=po)


@pytest.mark.django_db
@pytest.mark.parametrize("state", list(S.values))
@pytest.mark.parametrize("action", list(TRANSITIONS))
def test_state_transition_table(admin_emp, make_po, state, action):
    """State-transition testing: each of the 9 actions from each of the 8 states (72 cases)."""
    po = make_po(admin_emp, quantities=(10,))
    PurchaseOrder.objects.filter(pk=po.pk).update(status=state)
    po.refresh_from_db()
    allowed_from, to_state, _ = TRANSITIONS[action]

    if state in allowed_from:
        run_action(action, admin_emp, po)
        if action == "delete":
            assert not PurchaseOrder.objects.filter(pk=po.pk).exists()
            return
        po.refresh_from_db()
        if action == "receive":
            assert po.status == S.PARTIALLY_RECEIVED  # 1 of 10 received
        elif to_state is not None:
            assert po.status == to_state
    else:
        with pytest.raises(InvalidTransitionError):
            run_action(action, admin_emp, po)
        po.refresh_from_db()
        assert po.status == state  # nothing changed


@pytest.mark.django_db
class TestCreateRules:
    def test_po_number_and_default_unit_cost(self, staff_emp, make_supplier, make_product):
        product = make_product(cost_price=Decimal("42.50"))
        po = services.create_po(
            actor=staff_emp,
            supplier=make_supplier(),
            order_date=timezone.localdate(),
            lines=[{"product": product, "quantity": 3, "unit_cost": None}],
        )
        assert po.po_number == f"PO-{timezone.localdate().year}-{po.pk:05d}"
        assert po.status == S.DRAFT
        assert po.lines.get().unit_cost == Decimal("42.50")
        assert po.total == Decimal("127.50")

    def test_needs_at_least_one_line(self, staff_emp, make_supplier):
        with pytest.raises(BusinessRuleError, match="at least one"):
            services.create_po(actor=staff_emp, supplier=make_supplier(), order_date=timezone.localdate(), lines=[])

    def test_same_product_twice_rejected(self, staff_emp, make_supplier, make_product):
        """BR-12."""
        p = make_product()
        with pytest.raises(BusinessRuleError, match="more than once"):
            services.create_po(
                actor=staff_emp,
                supplier=make_supplier(),
                order_date=timezone.localdate(),
                lines=[{"product": p, "quantity": 1}, {"product": p, "quantity": 2}],
            )

    def test_inactive_supplier_or_product_rejected(self, staff_emp, make_supplier, make_product):
        """BR-08, BR-10."""
        with pytest.raises(BusinessRuleError, match="inactive"):
            services.create_po(
                actor=staff_emp,
                supplier=make_supplier(is_active=False),
                order_date=timezone.localdate(),
                lines=[{"product": make_product(), "quantity": 1}],
            )
        with pytest.raises(BusinessRuleError, match="inactive"):
            services.create_po(
                actor=staff_emp,
                supplier=make_supplier(),
                order_date=timezone.localdate(),
                lines=[{"product": make_product(is_active=False), "quantity": 1}],
            )

    def test_expected_date_before_order_date_rejected(self, staff_emp, make_supplier, make_product):
        """EC-11 / BR-18."""
        today = timezone.localdate()
        with pytest.raises(Exception):  # noqa: B017 — model validation error
            services.create_po(
                actor=staff_emp,
                supplier=make_supplier(),
                order_date=today,
                expected_date=today - timezone.timedelta(days=1),
                lines=[{"product": make_product(), "quantity": 1}],
            )

    def test_database_refuses_received_more_than_ordered(self, staff_emp, make_po):
        po = make_po(staff_emp, quantities=(5,))
        with pytest.raises(IntegrityError), transaction.atomic():
            PurchaseOrderLine.objects.filter(purchase_order=po).update(quantity_received=6)


@pytest.mark.django_db
class TestApprovalRules:
    def test_manager_cannot_approve_own_po(self, manager_emp, make_po):
        """BR-13: separation of duties."""
        po = make_po(manager_emp, steps=["submit"])
        with pytest.raises(PermissionDenied):
            services.approve_po(actor=manager_emp, po=po)
        with pytest.raises(PermissionDenied):
            services.reject_po(actor=manager_emp, po=po, reason="x")

    def test_another_manager_can_approve(self, manager_emp, make_employee, make_po):
        other = make_employee(role="MANAGER")
        po = make_po(manager_emp, steps=["submit", "approve"], approver=other)
        assert po.status == S.APPROVED and po.decided_by == other

    def test_admin_can_approve_own_po(self, admin_emp, make_po):
        """D6: administrators have full access and are exempt."""
        po = make_po(admin_emp, steps=["submit", "approve"], approver=admin_emp)
        assert po.status == S.APPROVED

    def test_staff_cannot_approve(self, staff_emp, make_employee, make_po):
        po = make_po(make_employee(), steps=["submit"])
        with pytest.raises(PermissionDenied):
            services.approve_po(actor=staff_emp, po=po)

    def test_staff_cannot_touch_another_persons_draft(self, staff_emp, make_employee, make_po):
        po = make_po(make_employee())
        with pytest.raises(PermissionDenied):
            services.submit_po(actor=staff_emp, po=po)
        with pytest.raises(PermissionDenied):
            services.delete_draft(actor=staff_emp, po=po)

    def test_reject_needs_reason_then_revise_and_resubmit(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit"])
        with pytest.raises(BusinessRuleError, match="reason"):
            services.reject_po(actor=manager_emp, po=po, reason="   ")
        services.reject_po(actor=manager_emp, po=po, reason="Wrong supplier")
        po.refresh_from_db()
        assert po.status == S.REJECTED and po.rejection_reason == "Wrong supplier"
        services.revise_po(actor=staff_emp, po=po)
        services.submit_po(actor=staff_emp, po=po)
        po.refresh_from_db()
        assert po.status == S.SUBMITTED

    def test_submit_blocked_if_product_became_inactive(self, staff_emp, make_po):
        """EC-17."""
        po = make_po(staff_emp)
        Product.objects.filter(pk=po.lines.first().product_id).update(is_active=False)
        with pytest.raises(BusinessRuleError, match="inactive"):
            services.submit_po(actor=staff_emp, po=po)

    def test_every_step_is_logged(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        receive_all(staff_emp, po)
        actions = list(
            ActivityLog.objects.filter(entity_type="PurchaseOrder", entity_id=str(po.pk))
            .order_by("id")
            .values_list("action", flat=True)
        )
        assert actions == [Action.CREATE, Action.PO_SUBMIT, Action.PO_APPROVE, Action.PO_RECEIVE]


@pytest.mark.django_db
class TestReceiving:
    def test_full_receipt_updates_stock_lines_and_status(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, quantities=(10, 4), steps=["submit", "approve"], approver=manager_emp)
        receipt = receive_all(staff_emp, po)
        po.refresh_from_db()
        assert po.status == S.RECEIVED
        assert receipt.grn_number.startswith("GRN-")
        for line in po.lines.select_related("product"):
            assert line.quantity_received == line.quantity_ordered
            assert line.product.quantity_on_hand == line.quantity_ordered
        movements = StockMovement.objects.filter(movement_type=MovementType.RECEIPT)
        assert movements.count() == 2 and set(movements.values_list("reason", flat=True)) == {Reason.PURCHASE}
        assert check_stock_integrity() == []

    def test_partial_then_rest(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, quantities=(10,), steps=["submit", "approve"], approver=manager_emp)
        line = po.lines.get()
        services.receive_goods(actor=staff_emp, po=po, quantities={line.pk: 4}, received_date=timezone.localdate())
        po.refresh_from_db()
        assert po.status == S.PARTIALLY_RECEIVED and po.lines.get().outstanding == 6
        services.receive_goods(actor=staff_emp, po=po, quantities={line.pk: 6}, received_date=timezone.localdate())
        po.refresh_from_db()
        assert po.status == S.RECEIVED
        # INV-3: received quantity equals the sum of its receipt lines
        assert GoodsReceiptLine.objects.filter(po_line=line).aggregate(t=Sum("quantity"))["t"] == 10

    def test_over_receipt_rolls_back_everything(self, staff_emp, manager_emp, make_po):
        """EC-15 / BR-14: one bad line cancels the whole receipt."""
        po = make_po(staff_emp, quantities=(10, 5), steps=["submit", "approve"], approver=manager_emp)
        first, second = po.lines.all()
        with pytest.raises(BusinessRuleError, match="outstanding"):
            services.receive_goods(
                actor=staff_emp, po=po, quantities={first.pk: 10, second.pk: 6}, received_date=timezone.localdate()
            )
        assert not StockMovement.objects.exists()
        assert not po.receipts.exists()
        assert all(line.quantity_received == 0 for line in po.lines.all())
        po.refresh_from_db()
        assert po.status == S.APPROVED

    def test_all_zero_quantities_rejected(self, staff_emp, manager_emp, make_po):
        """EC-16."""
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        with pytest.raises(BusinessRuleError, match="at least one"):
            receive_all(staff_emp, po, fraction=0)

    def test_line_from_another_po_rejected(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        other = make_po(staff_emp)
        with pytest.raises(BusinessRuleError, match="do not belong"):
            services.receive_goods(
                actor=staff_emp, po=po, quantities={other.lines.first().pk: 1}, received_date=timezone.localdate()
            )

    @pytest.mark.parametrize("bad", [-1, 1.5, "2", True])
    def test_bad_quantities_rejected(self, staff_emp, manager_emp, make_po, bad):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        with pytest.raises(BusinessRuleError):
            services.receive_goods(
                actor=staff_emp, po=po, quantities={po.lines.first().pk: bad}, received_date=timezone.localdate()
            )

    def test_cannot_cancel_after_receiving_but_can_close(self, staff_emp, manager_emp, make_po):
        """BR-15."""
        po = make_po(staff_emp, quantities=(10,), steps=["submit", "approve"], approver=manager_emp)
        receive_all(staff_emp, po, fraction=0.5)
        po.refresh_from_db()
        with pytest.raises(InvalidTransitionError):
            services.cancel_po(actor=manager_emp, po=po, reason="No longer needed")
        services.close_po(actor=manager_emp, po=po, reason="Supplier cannot deliver the rest")
        po.refresh_from_db()
        assert po.status == S.CLOSED and po.close_reason

    def test_delivery_details_are_saved(self, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        receipt = services.receive_goods(
            actor=staff_emp,
            po=po,
            quantities={po.lines.first().pk: 1},
            received_date=timezone.localdate(),
            delivery_challan_no=" DC-77 ",
            vehicle_no="DM-TA-1234",
            driver_name="Karim",
            driver_phone="01711000000",
            remarks="Bags slightly wet",
        )
        assert receipt.delivery_challan_no == "DC-77" and receipt.driver_name == "Karim"


@pytest.mark.django_db
class TestOpenPOBlocksDeactivation:
    """BR-09: products and suppliers on an open PO cannot be deactivated."""

    def test_product_on_submitted_po(self, staff_emp, admin_emp, make_po):
        po = make_po(staff_emp, steps=["submit"])
        product = po.lines.first().product
        with pytest.raises(BusinessRuleError, match="open purchase order"):
            catalog_services.set_product_active(actor=admin_emp, product=product, active=False)

    def test_supplier_with_approved_po(self, staff_emp, admin_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        with pytest.raises(BusinessRuleError, match="open purchase order"):
            supplier_services.set_supplier_active(actor=admin_emp, supplier=po.supplier, active=False)

    def test_allowed_once_po_is_cancelled_or_draft(self, staff_emp, admin_emp, manager_emp, make_po):
        draft = make_po(staff_emp)
        catalog_services.set_product_active(actor=admin_emp, product=draft.lines.first().product, active=False)
        po = make_po(staff_emp, steps=["submit"])
        services.cancel_po(actor=manager_emp, po=po, reason="Duplicate")
        supplier_services.set_supplier_active(actor=admin_emp, supplier=po.supplier, active=False)
