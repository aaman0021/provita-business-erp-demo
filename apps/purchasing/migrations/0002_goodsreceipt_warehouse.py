"""Goods receipts record the warehouse they were received into (week 1 of the structure plan).

Existing receipts were posted before warehouses existed, i.e. into the store that became the Main
Warehouse (inventory 0003), so they are linked to it. Reversible.
"""

import django.db.models.deletion
from django.db import migrations, models


def link_existing(apps, schema_editor):
    GoodsReceipt = apps.get_model("purchasing", "GoodsReceipt")
    Warehouse = apps.get_model("inventory", "Warehouse")
    if GoodsReceipt.objects.exists():
        main = Warehouse.objects.get(code="WH-MAIN")
        GoodsReceipt.objects.filter(warehouse__isnull=True).update(warehouse=main)


class Migration(migrations.Migration):
    dependencies = [
        ("purchasing", "0001_initial"),
        ("inventory", "0003_move_stock_into_main_warehouse"),
    ]

    operations = [
        migrations.AddField(
            model_name="goodsreceipt",
            name="warehouse",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="goods_receipts",
                to="inventory.warehouse",
            ),
        ),
        migrations.RunPython(link_existing, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="goodsreceipt",
            name="warehouse",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="goods_receipts",
                to="inventory.warehouse",
            ),
        ),
    ]
