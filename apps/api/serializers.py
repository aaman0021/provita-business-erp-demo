"""JSON shapes for the API.

Money fields (cost prices, stock value, PO unit costs and totals) are removed for roles without
`finance.view`, exactly as the web pages hide them (FinanceFieldsMixin).
Input serializers only validate shape; business rules live in the services.
"""

from rest_framework import serializers

from apps.accounts.permissions import can
from apps.catalog.models import Product
from apps.inventory.models import Reason, StockMovement, Warehouse
from apps.purchasing.models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine
from apps.suppliers.models import Supplier


class FinanceFieldsMixin:
    finance_fields: tuple[str, ...] = ()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request is None or not can(request.user, "finance.view"):
            for name in self.finance_fields:
                data.pop(name, None)
        return data


# --- Read -------------------------------------------------------------------------------------


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ["id", "code", "name", "contact_person", "email", "phone", "address", "is_active"]


class ProductSerializer(FinanceFieldsMixin, serializers.ModelSerializer):
    finance_fields = ("cost_price", "stock_value")
    category = serializers.CharField(source="category.name")
    preferred_supplier = serializers.SlugRelatedField(slug_field="code", read_only=True)
    stock_status = serializers.CharField()
    stock_value = serializers.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "name",
            "category",
            "preferred_supplier",
            "unit",
            "quantity_on_hand",
            "reorder_level",
            "stock_status",
            "cost_price",
            "selling_price",
            "stock_value",
            "is_active",
        ]


class StockMovementSerializer(serializers.ModelSerializer):
    reference = serializers.CharField()
    warehouse = serializers.SlugRelatedField(slug_field="code", read_only=True)
    sku = serializers.CharField(source="product.sku")
    performed_by = serializers.CharField(source="performed_by.employee_id")

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "reference",
            "product",
            "sku",
            "warehouse",
            "movement_type",
            "quantity",
            "balance_after",
            "warehouse_balance_after",
            "reason",
            "note",
            "performed_by",
            "created_at",
        ]


class PurchaseOrderLineSerializer(FinanceFieldsMixin, serializers.ModelSerializer):
    finance_fields = ("unit_cost", "line_total")
    sku = serializers.CharField(source="product.sku")
    outstanding = serializers.IntegerField()
    line_total = serializers.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        model = PurchaseOrderLine
        fields = [
            "id",
            "product",
            "sku",
            "quantity_ordered",
            "quantity_received",
            "outstanding",
            "unit_cost",
            "line_total",
        ]


class PurchaseOrderSerializer(FinanceFieldsMixin, serializers.ModelSerializer):
    finance_fields = ("total",)
    supplier = serializers.SlugRelatedField(slug_field="code", read_only=True)
    created_by = serializers.CharField(source="created_by.employee_id")
    lines = PurchaseOrderLineSerializer(many=True, read_only=True)
    total = serializers.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "po_number",
            "status",
            "supplier",
            "order_date",
            "expected_date",
            "notes",
            "created_by",
            "submitted_at",
            "decided_at",
            "rejection_reason",
            "close_reason",
            "lines",
            "total",
        ]


class GoodsReceiptSerializer(serializers.ModelSerializer):
    purchase_order = serializers.CharField(source="purchase_order.po_number")
    received_by = serializers.CharField(source="received_by.employee_id")
    total_quantity = serializers.IntegerField()

    class Meta:
        model = GoodsReceipt
        fields = [
            "id",
            "grn_number",
            "purchase_order",
            "received_date",
            "delivery_challan_no",
            "vehicle_no",
            "driver_name",
            "driver_phone",
            "remarks",
            "received_by",
            "total_quantity",
        ]


# --- Write (input shapes only) ----------------------------------------------------------------


class TokenRequestSerializer(serializers.Serializer):
    employee_id = serializers.CharField(max_length=20)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class StockIssueSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    # Optional: the default warehouse is used when it is left out.
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.all(), required=False, default=None)
    quantity = serializers.IntegerField(min_value=1)
    reason = serializers.ChoiceField(choices=Reason.choices)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class StockAdjustSerializer(StockIssueSerializer):
    direction = serializers.ChoiceField(choices=[("IN", "In"), ("OUT", "Out")])


class POLineInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    quantity = serializers.IntegerField(min_value=1)
    unit_cost = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)


class POCreateSerializer(serializers.Serializer):
    supplier = serializers.PrimaryKeyRelatedField(queryset=Supplier.objects.all())
    order_date = serializers.DateField()
    expected_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = POLineInputSerializer(many=True)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class ReceiveLineSerializer(serializers.Serializer):
    line = serializers.IntegerField(help_text="Purchase-order line id")
    quantity = serializers.IntegerField(min_value=0)


class ReceiveSerializer(serializers.Serializer):
    received_date = serializers.DateField()
    lines = ReceiveLineSerializer(many=True)
    delivery_challan_no = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")
    vehicle_no = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    driver_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    driver_phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    remarks = serializers.CharField(required=False, allow_blank=True, default="")
