"""Product and category model rules: SKU, prices, stock status, database constraints."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.catalog.models import Category, Product, StockStatus


@pytest.mark.django_db
class TestCategoryModel:
    def test_name_unique_ignoring_case(self, make_category):
        make_category(name="Raw Materials")
        with pytest.raises(ValidationError):
            Category(name="raw materials").full_clean()
        with pytest.raises(IntegrityError), transaction.atomic():
            Category.objects.create(name="RAW MATERIALS")

    def test_name_is_trimmed(self):
        assert Category.objects.create(name="  Packaging  ").name == "Packaging"


@pytest.mark.django_db
class TestProductModel:
    def test_sku_trimmed_and_upper_cased(self, make_product):
        assert make_product(sku="  rm-maize-01 ").sku == "RM-MAIZE-01"

    def test_sku_unique_ignoring_case(self, make_product):
        """BR-01 / EC-09."""
        make_product(sku="ABC-1")
        with pytest.raises(IntegrityError), transaction.atomic():
            make_product(sku="abc-1")

    @pytest.mark.parametrize("bad_sku", ["A", "AB CD", "AB#1", "-AB", "A" * 33, "ÄBC"])
    def test_invalid_skus_rejected(self, make_category, owner, bad_sku):
        product = Product(
            sku=bad_sku.upper(), name="X", category=make_category(), cost_price=1, selling_price=1, created_by=owner
        )
        with pytest.raises(ValidationError):
            product.full_clean()

    @pytest.mark.parametrize(
        "price, valid",
        [
            ("-0.01", False),
            ("0", True),
            ("0.001", False),
            ("9999999999.99", True),
            ("10000000000.00", False),
        ],
    )
    def test_price_boundaries(self, make_category, owner, price, valid):
        """EC-08: prices are >= 0, two decimals, at most 9,999,999,999.99."""
        product = Product(
            sku="P-1",
            name="X",
            category=make_category(),
            cost_price=Decimal(price),
            selling_price=Decimal("1"),
            created_by=owner,
        )
        if valid:
            product.full_clean()
        else:
            with pytest.raises(ValidationError):
                product.full_clean()

    def test_negative_price_blocked_by_database(self, make_product):
        product = make_product()
        with pytest.raises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=product.pk).update(cost_price=Decimal("-1"))

    def test_negative_stock_blocked_by_database(self, make_product):
        """INV-2: quantity on hand can never be negative."""
        product = make_product()
        with pytest.raises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=product.pk).update(quantity_on_hand=-1)

    def test_reorder_level_upper_limit(self, make_category, owner):
        product = Product(
            sku="P-2",
            name="X",
            category=make_category(),
            cost_price=1,
            selling_price=1,
            reorder_level=1_000_001,
            created_by=owner,
        )
        with pytest.raises(ValidationError):
            product.full_clean()

    def test_category_in_use_cannot_be_deleted(self, make_product):
        product = make_product()
        from django.db.models import ProtectedError

        with pytest.raises(ProtectedError):
            product.category.delete()

    def test_new_product_starts_with_zero_stock(self, make_product):
        assert make_product().quantity_on_hand == 0

    def test_selling_below_cost_flag(self, make_product):
        assert make_product(cost_price=Decimal("10"), selling_price=Decimal("9.99")).is_selling_below_cost
        assert not make_product(cost_price=Decimal("10"), selling_price=Decimal("10")).is_selling_below_cost


@pytest.mark.django_db
class TestStockStatus:
    """BR-17: Out when 0; Low when 0 < on hand <= reorder level; reorder level 0 = never low."""

    @pytest.mark.parametrize(
        "on_hand, reorder, expected",
        [
            (0, 0, StockStatus.OUT),
            (0, 10, StockStatus.OUT),
            (1, 10, StockStatus.LOW),
            (10, 10, StockStatus.LOW),
            (11, 10, StockStatus.OK),
            (5, 0, StockStatus.OK),
        ],
    )
    def test_status_property_and_filter_agree(self, make_product, on_hand, reorder, expected):
        product = make_product(reorder_level=reorder)
        Product.objects.filter(pk=product.pk).update(quantity_on_hand=on_hand)
        product.refresh_from_db()
        assert product.stock_status == expected
        assert list(Product.objects.with_stock_status(expected)) == [product]
        for other in set(StockStatus.values) - {expected}:
            assert not Product.objects.with_stock_status(other).exists()

    def test_stock_value(self, make_product):
        product = make_product(cost_price=Decimal("12.50"))
        Product.objects.filter(pk=product.pk).update(quantity_on_hand=4)
        product.refresh_from_db()
        assert product.stock_value == Decimal("50.00")
