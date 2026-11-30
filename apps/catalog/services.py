"""Business logic for categories and products."""

from django.db import transaction

from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError
from apps.core.registry import deactivation_blockers
from apps.core.services import apply_changes, set_active_with_log

from .models import Category, Product

CATEGORY_FIELDS = ("item_group", "name", "description")
# quantity_on_hand is deliberately NOT here: only inventory services may change it (BR-03).
PRODUCT_FIELDS = (
    "sku",
    "name",
    "description",
    "category",
    "preferred_supplier",
    "unit",
    "cost_price",
    "selling_price",
    "reorder_level",
)


# --- Categories -------------------------------------------------------------------


@transaction.atomic
def create_category(*, actor, data: dict, request=None) -> Category:
    ensure_can(actor, "category.manage")
    category = Category(**{f: data[f] for f in CATEGORY_FIELDS if f in data})
    category.full_clean()
    category.save()
    log_activity(actor=actor, action=Action.CREATE, entity=category, request=request)
    return category


@transaction.atomic
def update_category(*, actor, category: Category, data: dict, request=None) -> Category:
    ensure_can(actor, "category.manage")
    category = Category.objects.select_for_update().get(pk=category.pk)
    changes = apply_changes(category, data, CATEGORY_FIELDS)
    category.full_clean()
    category.save()
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=category, changes=changes, request=request)
    return category


@transaction.atomic
def set_category_active(*, actor, category: Category, active: bool, request=None) -> Category:
    """A category that still has active products cannot be deactivated (BR-21)."""
    ensure_can(actor, "category.manage")
    category = Category.objects.select_for_update().get(pk=category.pk)
    if not active:
        active_products = category.products.filter(is_active=True).count()
        if active_products:
            raise BusinessRuleError(
                f"'{category.name}' still has {active_products} active product(s). Move or deactivate them first."
            )
    return set_active_with_log(actor=actor, instance=category, active=active, request=request)


# --- Products -----------------------------------------------------------------------


def _check_links_active(product: Product, changed_fields=None) -> None:
    """New or changed links must point to an active category and an active supplier."""
    if changed_fields is None or "category" in changed_fields:
        if product.category_id and not product.category.is_active:
            raise BusinessRuleError(f"Category '{product.category}' is inactive. Choose an active category.")
    if changed_fields is None or "preferred_supplier" in changed_fields:
        supplier = product.preferred_supplier
        if supplier is not None and not supplier.is_active:
            raise BusinessRuleError(f"Supplier '{supplier}' is inactive. Choose an active supplier.")


@transaction.atomic
def create_product(*, actor, data: dict, request=None) -> Product:
    ensure_can(actor, "product.create")
    product = Product(created_by=actor, **{f: data[f] for f in PRODUCT_FIELDS if f in data})
    product.sku = (product.sku or "").strip().upper()
    _check_links_active(product)
    product.full_clean()
    product.save()
    log_activity(actor=actor, action=Action.CREATE, entity=product, request=request)
    return product


@transaction.atomic
def update_product(*, actor, product: Product, data: dict, request=None) -> Product:
    ensure_can(actor, "product.update")
    product = Product.objects.select_for_update().get(pk=product.pk)
    if "sku" in data:
        data = {**data, "sku": (data["sku"] or "").strip().upper()}
    changes = apply_changes(product, data, PRODUCT_FIELDS)
    _check_links_active(product, changed_fields=changes)
    product.full_clean()
    product.save()
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=product, changes=changes, request=request)
    return product


@transaction.atomic
def set_product_active(*, actor, product: Product, active: bool, request=None) -> Product:
    """Deactivate/reactivate a product. Reactivation needs an active category.

    Deactivation is blocked while the product is on an open purchase order (BR-09).
    """
    ensure_can(actor, "product.deactivate")
    product = Product.objects.select_for_update().select_related("category").get(pk=product.pk)
    if active and not product.category.is_active:
        raise BusinessRuleError(f"Reactivate the category '{product.category}' first.")
    if not active:
        blockers = deactivation_blockers(product)  # e.g. open purchase orders (BR-09)
        if blockers:
            raise BusinessRuleError(" ".join(blockers))
    return set_active_with_log(actor=actor, instance=product, active=active, request=request)
