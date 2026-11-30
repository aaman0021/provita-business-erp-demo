"""The week-1 data migration (inventory 0002 → 0004, purchasing 0002) on a real database, forward and back.

Forward: every existing stock movement goes into the new default Main Warehouse with its warehouse balance
set, each product gets one stock balance equal to its quantity on hand, and goods receipts are linked to
the Main Warehouse. Backward: all of that is removed again and the movements are untouched.
"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

# Accounts and catalog stay at their current state; only inventory and purchasing go back and forth.
CURRENT = [("accounts", "0005_approvalpolicy"), ("catalog", "0002_itemgroup_category_item_group")]
BEFORE = [("inventory", "0001_initial"), ("purchasing", "0001_initial"), *CURRENT]
AFTER = [("inventory", "0004_movement_warehouse_required"), ("purchasing", "0002_goodsreceipt_warehouse"), *CURRENT]


def _migrate(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(target)
    return executor.loader.project_state(target).apps


@pytest.mark.django_db(transaction=True)
def test_stock_moves_into_main_warehouse_and_back():
    try:
        old = _migrate(BEFORE)
        User = old.get_model("accounts", "User")
        Category, Product = old.get_model("catalog", "Category"), old.get_model("catalog", "Product")
        StockMovement = old.get_model("inventory", "StockMovement")
        user = User.objects.create(employee_id="MIG-STOCK", full_name="Migration test", password="!")
        category = Category.objects.create(name="Migration category")
        held = Product.objects.create(
            sku="MIG-1",
            name="Held",
            category=category,
            cost_price=1,
            selling_price=1,
            created_by=user,
            quantity_on_hand=7,
        )
        Product.objects.create(
            sku="MIG-2", name="Never moved", category=category, cost_price=1, selling_price=1, created_by=user
        )
        StockMovement.objects.create(
            product=held,
            movement_type="ADJUSTMENT_IN",
            quantity=10,
            balance_after=10,
            reason="OPENING_BALANCE",
            performed_by=user,
        )
        StockMovement.objects.create(
            product=held, movement_type="ISSUE", quantity=-3, balance_after=7, reason="INTERNAL_USE", performed_by=user
        )

        new = _migrate(AFTER)
        Warehouse = new.get_model("inventory", "Warehouse")
        StockMovement, StockBalance = (
            new.get_model("inventory", "StockMovement"),
            new.get_model("inventory", "StockBalance"),
        )
        main = Warehouse.objects.get(code="WH-MAIN")
        assert main.is_default and main.kind == "STORAGE"
        moves = list(
            StockMovement.objects.order_by("id").values_list("warehouse_id", "balance_after", "warehouse_balance_after")
        )
        assert moves == [(main.pk, 10, 10), (main.pk, 7, 7)]
        balances = dict(StockBalance.objects.values_list("product__sku", "quantity"))
        assert balances == {"MIG-1": 7}  # a product that never moved needs no balance row

        old = _migrate(BEFORE)
        assert old.get_model("inventory", "StockMovement").objects.count() == 2
        assert not {f.name for f in old.get_model("inventory", "StockMovement")._meta.get_fields()} & {
            "warehouse",
            "warehouse_balance_after",
        }
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
