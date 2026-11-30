"""Data migration (week 1 of the structure plan, owner decision 2026-11-17).

Forward: create the default "Main Warehouse" (WH-MAIN), put every existing stock movement in it, set
each movement's warehouse balance (= its total balance, since there was only one store) and create one
stock balance per product equal to its quantity on hand. Nothing is deleted.

Backward: remove the balances and the warehouse links, then the Main Warehouse, so the schema change can
be rolled back.
"""

from django.db import migrations


def forward(apps, schema_editor):
    Warehouse = apps.get_model("inventory", "Warehouse")
    StockMovement = apps.get_model("inventory", "StockMovement")
    StockBalance = apps.get_model("inventory", "StockBalance")
    Product = apps.get_model("catalog", "Product")

    main, _ = Warehouse.objects.get_or_create(
        code="WH-MAIN",
        defaults={"name": "Main Warehouse", "kind": "STORAGE", "is_default": True, "location": "Head office store"},
    )
    # Historical models have no custom save()/update() guards, so the immutable ledger can be filled in
    # here — the only time movements are ever touched after creation.
    for movement in StockMovement.objects.filter(warehouse__isnull=True).only("pk", "balance_after"):
        StockMovement.objects.filter(pk=movement.pk).update(warehouse=main, warehouse_balance_after=movement.balance_after)
    for product in Product.objects.all().only("pk", "quantity_on_hand"):
        if product.quantity_on_hand or StockMovement.objects.filter(product_id=product.pk).exists():
            StockBalance.objects.get_or_create(warehouse=main, product=product, defaults={"quantity": product.quantity_on_hand})


def backward(apps, schema_editor):
    Warehouse = apps.get_model("inventory", "Warehouse")
    StockMovement = apps.get_model("inventory", "StockMovement")
    StockBalance = apps.get_model("inventory", "StockBalance")
    StockBalance.objects.all().delete()
    StockMovement.objects.update(warehouse=None, warehouse_balance_after=None)
    Warehouse.objects.filter(code="WH-MAIN").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0002_stockbalance_stockdamage_stocktransfer_and_more"),
        ("catalog", "0002_itemgroup_category_item_group"),
    ]

    operations = [migrations.RunPython(forward, backward)]
