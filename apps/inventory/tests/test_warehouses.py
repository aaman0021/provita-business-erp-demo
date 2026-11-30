"""Week 1: stock per warehouse, transfers, putaway, damage reports and approval policies."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import ApprovalDocument, ApprovalPolicy, Role
from apps.core.exceptions import BusinessRuleError
from apps.inventory import services
from apps.inventory.models import (
    DocStatus,
    MovementType,
    Reason,
    StockBalance,
    StockDamage,
    StockMovement,
    StockTransfer,
    TransferKind,
    Warehouse,
    WarehouseKind,
)
from apps.inventory.services import InsufficientStockError


@pytest.fixture
def main(db):
    return services.default_warehouse()


@pytest.fixture
def store_b(db):
    return Warehouse.objects.create(code="WH-B", name="Feed Mill Store")


@pytest.fixture
def receiving(db):
    return Warehouse.objects.create(code="RCV", name="Receiving Area", kind=WarehouseKind.RECEIVING)


@pytest.fixture
def stock(admin_emp, main):
    def _stock(product, quantity, warehouse=None):
        services.adjust_stock(
            actor=admin_emp,
            product=product,
            direction="IN",
            quantity=quantity,
            reason=Reason.OPENING_BALANCE,
            warehouse=warehouse or main,
        )
        product.refresh_from_db()
        return product

    return _stock


def held(product, warehouse) -> int:
    return (
        StockBalance.objects.filter(product=product, warehouse=warehouse).values_list("quantity", flat=True).first()
        or 0
    )


def require_transfer_approval(role=Role.MANAGER, min_value=0):
    ApprovalPolicy.objects.update_or_create(
        document_type=ApprovalDocument.STOCK_TRANSFER,
        defaults={"requires_approval": True, "approver_role": role, "min_value": min_value, "is_active": True},
    )


# --- Stock per warehouse -------------------------------------------------------------------------


@pytest.mark.django_db
class TestStockPerWarehouse:
    def test_a_fresh_database_gets_a_main_warehouse(self):
        Warehouse.objects.all().delete()
        warehouse = services.default_warehouse()
        assert (warehouse.code, warehouse.is_default, warehouse.kind) == ("WH-MAIN", True, WarehouseKind.STORAGE)

    def test_no_default_is_an_error_when_warehouses_exist(self, main, store_b):
        Warehouse.objects.filter(pk=main.pk).update(is_default=False)
        with pytest.raises(BusinessRuleError, match="No default warehouse"):
            services.default_warehouse()

    def test_movement_records_warehouse_and_both_balances(self, stock, make_product, main, store_b):
        product = stock(make_product(), 30, main)
        stock(product, 5, store_b)
        last = StockMovement.objects.filter(product=product).order_by("-id").first()
        assert (last.warehouse, last.quantity, last.warehouse_balance_after, last.balance_after) == (store_b, 5, 5, 35)
        assert held(product, main) == 30 and held(product, store_b) == 5
        product.refresh_from_db()
        assert product.quantity_on_hand == 35

    def test_cannot_take_more_than_is_in_that_warehouse(self, stock, make_product, admin_emp, main, store_b):
        """Enough stock in total is not enough: it must be in the warehouse it is taken from."""
        product = stock(stock(make_product(), 30, main), 5, store_b)
        with pytest.raises(InsufficientStockError, match="Feed Mill Store"):
            services.issue_stock(
                actor=admin_emp, product=product, quantity=6, reason=Reason.INTERNAL_USE, warehouse=store_b
            )
        assert held(product, store_b) == 5

    def test_inactive_warehouse_cannot_receive_but_can_send(self, stock, make_product, admin_emp, store_b):
        product = stock(make_product(), 4, store_b)
        Warehouse.objects.filter(pk=store_b.pk).update(is_active=False)
        store_b.refresh_from_db()
        with pytest.raises(BusinessRuleError, match="inactive"):
            stock(product, 1, store_b)
        services.issue_stock(
            actor=admin_emp, product=product, quantity=4, reason=Reason.INTERNAL_USE, warehouse=store_b
        )
        assert held(product, store_b) == 0

    def test_only_one_default_warehouse_in_the_database(self, main):
        with pytest.raises(IntegrityError), transaction.atomic():
            Warehouse.objects.create(code="WH-X", name="Second default", is_default=True)

    def test_integrity_check_covers_every_warehouse(self, stock, make_product, main, store_b):
        product = stock(stock(make_product(sku="INT-1"), 10, main), 3, store_b)
        assert services.check_stock_integrity() == []
        StockBalance.objects.filter(product=product, warehouse=store_b).update(quantity=7)  # tampering
        problems = services.check_stock_integrity()
        assert any(p.sku == "INT-1" and p.warehouse == "WH-B" for p in problems)


# --- Transfers and putaway --------------------------------------------------------------------------


@pytest.mark.django_db
class TestTransfers:
    def test_transfer_moves_stock_and_keeps_the_total(self, stock, make_product, staff_emp, main, store_b):
        product = stock(make_product(), 20, main)
        transfer = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 8}],
        )
        assert transfer.status == DocStatus.POSTED and transfer.number.startswith("TRF-")
        assert (held(product, main), held(product, store_b)) == (12, 8)
        product.refresh_from_db()
        assert product.quantity_on_hand == 20
        line = transfer.lines.get()
        assert (line.out_movement.movement_type, line.in_movement.movement_type) == (
            MovementType.TRANSFER_OUT,
            MovementType.TRANSFER_IN,
        )
        assert services.check_stock_integrity() == []

    def test_all_lines_or_none(self, stock, make_product, staff_emp, main, store_b):
        enough, short = stock(make_product(), 10, main), stock(make_product(), 2, main)
        with pytest.raises(InsufficientStockError):
            services.create_transfer(
                actor=staff_emp,
                kind=TransferKind.TRANSFER,
                from_warehouse=main,
                to_warehouse=store_b,
                lines=[{"product": enough, "quantity": 5}, {"product": short, "quantity": 3}],
            )
        assert held(enough, store_b) == 0 and not StockTransfer.objects.exists()

    def test_same_warehouse_or_duplicate_lines_are_refused(self, stock, make_product, staff_emp, main, store_b):
        product = stock(make_product(), 10, main)
        with pytest.raises(BusinessRuleError, match="two different"):
            services.create_transfer(
                actor=staff_emp,
                kind=TransferKind.TRANSFER,
                from_warehouse=main,
                to_warehouse=main,
                lines=[{"product": product, "quantity": 1}],
            )
        with pytest.raises(BusinessRuleError, match="more than once"):
            services.create_transfer(
                actor=staff_emp,
                kind=TransferKind.TRANSFER,
                from_warehouse=main,
                to_warehouse=store_b,
                lines=[{"product": product, "quantity": 1}, {"product": product, "quantity": 2}],
            )

    def test_putaway_goes_from_receiving_into_storage(self, stock, make_product, staff_emp, receiving, main, store_b):
        product = stock(make_product(), 6, receiving)
        with pytest.raises(BusinessRuleError, match="receiving area into a storage"):
            services.create_transfer(
                actor=staff_emp,
                kind=TransferKind.PUTAWAY,
                from_warehouse=main,
                to_warehouse=store_b,
                lines=[{"product": product, "quantity": 1}],
            )
        putaway = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.PUTAWAY,
            from_warehouse=receiving,
            to_warehouse=main,
            lines=[{"product": product, "quantity": 6}],
            reference="GRN-2026-00001",
        )
        assert putaway.number.startswith("PUT-") and held(product, receiving) == 0 and held(product, main) == 6

    def test_goods_receipt_lands_in_the_receiving_area(
        self, staff_emp, manager_emp, make_supplier, make_product, receiving
    ):
        from apps.purchasing import services as po

        product = make_product()
        order = po.create_po(
            actor=staff_emp,
            supplier=make_supplier(),
            order_date=timezone.localdate(),
            lines=[{"product": product, "quantity": 4}],
        )
        po.submit_po(actor=staff_emp, po=order)
        po.approve_po(actor=manager_emp, po=order)
        receipt = po.receive_goods(
            actor=staff_emp, po=order, quantities={order.lines.get().pk: 4}, received_date=timezone.localdate()
        )
        assert receipt.warehouse == receiving and held(product, receiving) == 4


@pytest.mark.django_db
class TestApprovalPolicies:
    def test_default_policy_posts_transfers_at_once(self, stock, make_product, staff_emp, main, store_b):
        product = stock(make_product(), 5, main)
        transfer = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 5}],
        )
        assert transfer.status == DocStatus.POSTED

    def test_policy_holds_the_transfer_until_a_manager_approves(
        self, stock, make_product, staff_emp, manager_emp, main, store_b
    ):
        require_transfer_approval()
        product = stock(make_product(), 9, main)
        transfer = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 4}],
        )
        assert transfer.status == DocStatus.PENDING and held(product, store_b) == 0  # nothing moves yet
        with pytest.raises(PermissionDenied):
            services.approve_transfer(actor=staff_emp, transfer=transfer)  # staff are not the approver role
        services.approve_transfer(actor=manager_emp, transfer=transfer)
        transfer.refresh_from_db()
        assert (
            transfer.status == DocStatus.POSTED and transfer.decided_by == manager_emp and held(product, store_b) == 4
        )
        with pytest.raises(BusinessRuleError, match="posted already"):
            services.approve_transfer(actor=manager_emp, transfer=transfer)

    def test_nobody_approves_their_own_document_except_administrators(
        self, stock, make_product, manager_emp, admin_emp, main, store_b
    ):
        require_transfer_approval()
        product = stock(make_product(), 9, main)
        own = services.create_transfer(
            actor=manager_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 1}],
        )
        with pytest.raises(PermissionDenied):
            services.approve_transfer(actor=manager_emp, transfer=own)
        admins_own = services.create_transfer(
            actor=admin_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 1}],
        )
        services.approve_transfer(actor=admin_emp, transfer=admins_own)  # Administrators are exempt (D6)

    def test_minimum_value_decides_whether_approval_is_needed(self, stock, make_product, staff_emp, main, store_b):
        require_transfer_approval(min_value=Decimal("100.00"))
        cheap = stock(make_product(cost_price=Decimal("10.00")), 50, main)
        small = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": cheap, "quantity": 9}],
        )  # ৳90
        big = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": cheap, "quantity": 10}],
        )  # ৳100
        assert (small.status, big.status) == (DocStatus.POSTED, DocStatus.PENDING)

    def test_approval_rechecks_stock(self, stock, make_product, staff_emp, manager_emp, admin_emp, main, store_b):
        require_transfer_approval()
        product = stock(make_product(), 5, main)
        transfer = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 5}],
        )
        services.issue_stock(actor=admin_emp, product=product, quantity=3, reason=Reason.INTERNAL_USE, warehouse=main)
        with pytest.raises(InsufficientStockError):
            services.approve_transfer(actor=manager_emp, transfer=transfer)
        transfer.refresh_from_db()
        assert transfer.status == DocStatus.PENDING  # nothing half-done

    def test_reject_needs_a_reason_and_moves_nothing(self, stock, make_product, staff_emp, manager_emp, main, store_b):
        require_transfer_approval()
        product = stock(make_product(), 5, main)
        transfer = services.create_transfer(
            actor=staff_emp,
            kind=TransferKind.TRANSFER,
            from_warehouse=main,
            to_warehouse=store_b,
            lines=[{"product": product, "quantity": 2}],
        )
        with pytest.raises(BusinessRuleError, match="reason"):
            services.reject_transfer(actor=manager_emp, transfer=transfer, reason=" ")
        services.reject_transfer(actor=manager_emp, transfer=transfer, reason="Not needed")
        transfer.refresh_from_db()
        assert transfer.status == DocStatus.REJECTED and held(product, main) == 5


@pytest.mark.django_db
class TestDamage:
    def test_default_policy_needs_a_manager_then_writes_off(self, stock, make_product, staff_emp, manager_emp, main):
        product = stock(make_product(), 12, main)
        damage = services.report_damage(
            actor=staff_emp, warehouse=main, product=product, quantity=3, reason="DAMAGED", note="Wet bags"
        )
        assert damage.status == DocStatus.PENDING and held(product, main) == 12
        services.approve_damage(actor=manager_emp, damage=damage)
        damage.refresh_from_db()
        assert damage.status == DocStatus.POSTED and held(product, main) == 9
        assert (damage.movement.movement_type, damage.movement.reason) == (MovementType.ADJUSTMENT_OUT, "DAMAGED")

    def test_policy_can_switch_approval_off(self, stock, make_product, staff_emp, main):
        ApprovalPolicy.objects.create(document_type=ApprovalDocument.STOCK_DAMAGE, requires_approval=False)
        product = stock(make_product(), 4, main)
        damage = services.report_damage(
            actor=staff_emp, warehouse=main, product=product, quantity=4, reason="EXPIRED", note="Past expiry"
        )
        assert damage.status == DocStatus.POSTED and held(product, main) == 0

    def test_inactive_policy_falls_back_to_the_default(self, stock, make_product, staff_emp, main):
        ApprovalPolicy.objects.create(
            document_type=ApprovalDocument.STOCK_DAMAGE, requires_approval=False, is_active=False
        )
        product = stock(make_product(), 4, main)
        damage = services.report_damage(
            actor=staff_emp, warehouse=main, product=product, quantity=1, reason="DAMAGED", note="Dropped"
        )
        assert damage.status == DocStatus.PENDING

    def test_damage_needs_a_description_and_available_stock(self, stock, make_product, staff_emp, main):
        product = stock(make_product(), 2, main)
        with pytest.raises(BusinessRuleError, match="Describe"):
            services.report_damage(
                actor=staff_emp, warehouse=main, product=product, quantity=1, reason="DAMAGED", note="  "
            )
        with pytest.raises(InsufficientStockError):
            services.report_damage(
                actor=staff_emp, warehouse=main, product=product, quantity=3, reason="DAMAGED", note="x"
            )
        assert not StockDamage.objects.exists()

    @pytest.mark.parametrize("role", [Role.HR_OFFICER, Role.EMPLOYEE])
    def test_other_roles_cannot_report_or_transfer(self, make_employee, stock, make_product, main, store_b, role):
        user, product = make_employee(role=role), stock(make_product(), 2, main)
        with pytest.raises(PermissionDenied):
            services.report_damage(actor=user, warehouse=main, product=product, quantity=1, reason="DAMAGED", note="x")
        with pytest.raises(PermissionDenied):
            services.create_transfer(
                actor=user,
                kind=TransferKind.TRANSFER,
                from_warehouse=main,
                to_warehouse=store_b,
                lines=[{"product": product, "quantity": 1}],
            )
