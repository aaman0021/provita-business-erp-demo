"""Stock ledger: services, business rules, database rules and integrity (FR-INV-02…06, BR-03…08)."""

import random

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import Sum

from apps.audit.models import Action, ActivityLog
from apps.catalog.models import Product
from apps.core.exceptions import BusinessRuleError
from apps.inventory.models import ImmutableMovementError, MovementType, Reason, StockMovement
from apps.inventory.services import (
    InsufficientStockError,
    adjust_stock,
    check_stock_integrity,
    issue_stock,
)


def stock_in(actor, product, qty, reason=Reason.OPENING_BALANCE):
    return adjust_stock(actor=actor, product=product, direction="IN", quantity=qty, reason=reason)


def on_hand(product):
    return Product.objects.get(pk=product.pk).quantity_on_hand


@pytest.mark.django_db
class TestIssue:
    @pytest.mark.smoke
    def test_issue_reduces_stock_and_writes_ledger(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 100)
        movement = issue_stock(actor=staff_emp, product=product, quantity=30, reason=Reason.DISPATCH)
        assert on_hand(product) == 70
        assert movement.quantity == -30 and movement.balance_after == 70
        assert movement.movement_type == MovementType.ISSUE and movement.performed_by == staff_emp

    def test_issue_is_logged_with_old_and_new_balance(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 10)
        issue_stock(actor=staff_emp, product=product, quantity=4, reason=Reason.INTERNAL_USE)
        log = ActivityLog.objects.get(action=Action.STOCK_ISSUE)
        assert log.changes["quantity_on_hand"] == ["10", "6"]
        assert log.entity_id == str(product.pk)

    def test_issuing_exactly_everything_leaves_zero(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 5)
        issue_stock(actor=staff_emp, product=product, quantity=5, reason=Reason.DISPATCH)
        assert on_hand(product) == 0

    def test_cannot_issue_more_than_on_hand(self, staff_emp, make_product):
        """BR-04: stock can never go below zero, and nothing is written when refused."""
        product = make_product()
        stock_in(staff_emp, product, 5)
        with pytest.raises(InsufficientStockError):
            issue_stock(actor=staff_emp, product=product, quantity=6, reason=Reason.DISPATCH)
        assert on_hand(product) == 5
        assert StockMovement.objects.filter(product=product).count() == 1

    def test_cannot_issue_inactive_product(self, admin_emp, make_product):
        """BR-08."""
        product = make_product()
        stock_in(admin_emp, product, 5)
        Product.objects.filter(pk=product.pk).update(is_active=False)
        with pytest.raises(BusinessRuleError, match="inactive"):
            issue_stock(actor=admin_emp, product=product, quantity=1, reason=Reason.DISPATCH)

    @pytest.mark.parametrize("quantity", [0, -1, 1_000_001, 1.5, "3", True])
    def test_invalid_quantities_rejected(self, staff_emp, make_product, quantity):
        """EC-07 / BR-05: whole numbers from 1 to 1,000,000 only."""
        product = make_product()
        stock_in(staff_emp, product, 100)
        with pytest.raises(BusinessRuleError):
            issue_stock(actor=staff_emp, product=product, quantity=quantity, reason=Reason.DISPATCH)

    def test_maximum_quantity_accepted(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 1_000_000)
        assert on_hand(product) == 1_000_000

    @pytest.mark.parametrize("reason", [Reason.DAMAGED, Reason.OPENING_BALANCE, Reason.PURCHASE, "NONSENSE"])
    def test_wrong_reason_for_issue_rejected(self, staff_emp, make_product, reason):
        product = make_product()
        stock_in(staff_emp, product, 10)
        with pytest.raises(BusinessRuleError):
            issue_stock(actor=staff_emp, product=product, quantity=1, reason=reason)

    def test_reason_other_needs_a_note(self, staff_emp, make_product):
        """BR-06."""
        product = make_product()
        stock_in(staff_emp, product, 10)
        with pytest.raises(BusinessRuleError, match="note"):
            issue_stock(actor=staff_emp, product=product, quantity=1, reason=Reason.OTHER, note="   ")
        issue_stock(actor=staff_emp, product=product, quantity=1, reason=Reason.OTHER, note="Sample for lab")
        assert on_hand(product) == 9


@pytest.mark.django_db
class TestAdjust:
    def test_adjust_in_and_out(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 20)
        movement = adjust_stock(actor=staff_emp, product=product, direction="OUT", quantity=3, reason=Reason.EXPIRED)
        assert movement.movement_type == MovementType.ADJUSTMENT_OUT and movement.quantity == -3
        assert on_hand(product) == 17
        assert ActivityLog.objects.filter(action=Action.STOCK_ADJUST).count() == 2

    def test_cannot_adjust_out_below_zero(self, staff_emp, make_product):
        """EC-19."""
        product = make_product()
        stock_in(staff_emp, product, 2)
        with pytest.raises(InsufficientStockError):
            adjust_stock(actor=staff_emp, product=product, direction="OUT", quantity=3, reason=Reason.DAMAGED)

    @pytest.mark.parametrize(
        "direction, reason",
        [("IN", Reason.DAMAGED), ("IN", Reason.EXPIRED), ("OUT", Reason.OPENING_BALANCE), ("IN", Reason.DISPATCH)],
    )
    def test_reason_must_match_direction(self, staff_emp, make_product, direction, reason):
        product = make_product()
        stock_in(staff_emp, product, 10)
        with pytest.raises(BusinessRuleError):
            adjust_stock(actor=staff_emp, product=product, direction=direction, quantity=1, reason=reason)

    def test_invalid_direction_rejected(self, staff_emp, make_product):
        with pytest.raises(BusinessRuleError):
            adjust_stock(actor=staff_emp, product=make_product(), direction="UP", quantity=1, reason=Reason.OTHER)

    def test_inactive_product_can_only_be_adjusted_out(self, admin_emp, make_product):
        """BR-08: clear remaining stock of a discontinued product, but never add to it."""
        product = make_product()
        stock_in(admin_emp, product, 8)
        Product.objects.filter(pk=product.pk).update(is_active=False)
        with pytest.raises(BusinessRuleError, match="inactive"):
            stock_in(admin_emp, product, 1, reason=Reason.COUNT_CORRECTION)
        adjust_stock(actor=admin_emp, product=product, direction="OUT", quantity=8, reason=Reason.COUNT_CORRECTION)
        assert on_hand(product) == 0

    def test_mistake_is_corrected_with_opposite_adjustment(self, staff_emp, make_product):
        product = make_product()
        stock_in(staff_emp, product, 50)
        adjust_stock(actor=staff_emp, product=product, direction="OUT", quantity=5, reason=Reason.COUNT_CORRECTION)
        adjust_stock(actor=staff_emp, product=product, direction="IN", quantity=5, reason=Reason.COUNT_CORRECTION)
        assert on_hand(product) == 50
        assert StockMovement.objects.filter(product=product).count() == 3  # history kept


@pytest.mark.django_db
class TestLedgerIsPermanent:
    def test_movement_cannot_be_changed_or_deleted(self, staff_emp, make_product):
        """BR-07 / INV-6."""
        movement = stock_in(staff_emp, make_product(), 10)
        movement.note = "edited"
        with pytest.raises(ImmutableMovementError):
            movement.save()
        with pytest.raises(ImmutableMovementError):
            movement.delete()
        with pytest.raises(ImmutableMovementError):
            StockMovement.objects.all().update(quantity=999)
        with pytest.raises(ImmutableMovementError):
            StockMovement.objects.all().delete()

    def test_product_with_movements_cannot_be_deleted(self, staff_emp, make_product):
        from django.db.models import ProtectedError

        product = make_product()
        stock_in(staff_emp, product, 1)
        with pytest.raises(ProtectedError):
            product.delete()

    @pytest.mark.parametrize(
        "movement_type, quantity, balance",
        [
            (MovementType.ISSUE, 5, 5),  # an issue must be negative
            (MovementType.ADJUSTMENT_IN, -5, 5),  # an adjustment in must be positive
            (MovementType.RECEIPT, 0, 5),  # zero is never allowed
            (MovementType.ADJUSTMENT_IN, 5, -1),  # balance can never be negative
        ],
    )
    def test_database_rejects_inconsistent_rows(self, staff_emp, make_product, movement_type, quantity, balance):
        """Database CHECK constraints catch bugs that bypass the services."""
        with pytest.raises(IntegrityError), transaction.atomic():
            StockMovement.objects.create(
                product=make_product(),
                movement_type=movement_type,
                quantity=quantity,
                balance_after=balance,
                reason=Reason.OTHER,
                performed_by=staff_emp,
            )


@pytest.mark.django_db
class TestIntegrity:
    def test_random_sequences_keep_invariants(self, staff_emp, make_product):
        """INV-1, INV-2, INV-5 hold after many random valid and invalid operations."""
        rng = random.Random(2026)
        products = [make_product() for _ in range(3)]
        for _ in range(120):
            product = rng.choice(products)
            qty = rng.randint(1, 40)
            action = rng.choice(["in", "issue", "out"])
            try:
                if action == "in":
                    stock_in(staff_emp, product, qty, reason=Reason.COUNT_CORRECTION)
                elif action == "issue":
                    issue_stock(actor=staff_emp, product=product, quantity=qty, reason=Reason.DISPATCH)
                else:
                    adjust_stock(actor=staff_emp, product=product, direction="OUT", quantity=qty, reason=Reason.DAMAGED)
            except InsufficientStockError:
                pass
        for product in products:
            product.refresh_from_db()
            total = StockMovement.objects.filter(product=product).aggregate(t=Sum("quantity"))["t"] or 0
            assert product.quantity_on_hand == total >= 0
            latest = StockMovement.objects.filter(product=product).order_by("-created_at", "-id").first()
            assert latest is None or latest.balance_after == product.quantity_on_hand
        assert check_stock_integrity() == []

    def test_integrity_check_finds_tampering(self, staff_emp, make_product):
        product = make_product(sku="TAMPER-1")
        stock_in(staff_emp, product, 10)
        Product.objects.filter(pk=product.pk).update(quantity_on_hand=999)  # bypassing the services
        problems = check_stock_integrity()
        assert [p.sku for p in problems] == ["TAMPER-1"]
        assert problems[0].ledger_total == 10

    def test_integrity_command_exit_codes(self, staff_emp, make_product, capsys):
        product = make_product(sku="CMD-1")
        stock_in(staff_emp, product, 3)
        call_command("check_stock_integrity")
        assert "consistent" in capsys.readouterr().out
        Product.objects.filter(pk=product.pk).update(quantity_on_hand=4)
        with pytest.raises(SystemExit) as exit_info:
            call_command("check_stock_integrity")
        assert exit_info.value.code == 1
        assert "CMD-1" in capsys.readouterr().out

    def test_product_without_movements_but_with_stock_is_flagged(self, make_product):
        product = make_product(sku="GHOST-1")
        Product.objects.filter(pk=product.pk).update(quantity_on_hand=7)
        assert [p.sku for p in check_stock_integrity()] == ["GHOST-1"]
