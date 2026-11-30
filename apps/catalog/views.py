from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.listing import apply_sort
from apps.core.pagination import paginate

from . import services
from .forms import CategoryFilterForm, CategoryForm, ProductFilterForm, ProductForm
from .models import Category, Product

PRODUCT_SORTS = {
    "sku": "sku",
    "name": "name",
    "category": "category__name",
    "cost": "cost_price",
    "price": "selling_price",
    "stock": "quantity_on_hand",
}
CATEGORY_SORTS = {"name": "name", "products": "product_count"}


def _filter_status(queryset, status):
    if status == "active":
        return queryset.filter(is_active=True)
    if status == "inactive":
        return queryset.filter(is_active=False)
    return queryset


# --- Categories ----------------------------------------------------------------------


@require_permission("product.view")
def category_list(request):
    form = CategoryFilterForm(request.GET or None)
    categories = Category.objects.select_related("item_group").annotate(
        product_count=Count("products"),
        active_product_count=Count("products", filter=Q(products__is_active=True)),
    )
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            categories = categories.filter(Q(name__icontains=q) | Q(description__icontains=q))
        categories = _filter_status(categories, form.cleaned_data["status"])
    categories, sort = apply_sort(request, categories, CATEGORY_SORTS, "name")
    return render(
        request,
        "catalog/category_list.html",
        {
            "page": paginate(request, categories),
            "filter_form": form,
            "sort": sort,
            "can_manage": can(request.user, "category.manage"),
        },
    )


@require_permission("category.manage")
def category_create(request):
    form = CategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        category = services.create_category(actor=request.user, data=form.cleaned_data, request=request)
        messages.success(request, f"Category '{category.name}' created.")
        return redirect("catalog:category_list")
    return render(request, "catalog/category_form.html", {"form": form, "is_new": True})


@require_permission("category.manage")
def category_update(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        services.update_category(actor=request.user, category=category, data=form.cleaned_data, request=request)
        messages.success(request, f"Category '{category.name}' updated.")
        return redirect("catalog:category_list")
    return render(request, "catalog/category_form.html", {"form": form, "category": category, "is_new": False})


@require_POST
@require_permission("category.manage")
def category_set_active(request, pk):
    category = get_object_or_404(Category, pk=pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_category_active(actor=request.user, category=category, active=active, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Category '{category.name}' {'reactivated' if active else 'deactivated'}.")
    return redirect("catalog:category_list")


# --- Products ---------------------------------------------------------------------------


@require_permission("product.view")
def product_list(request):
    form = ProductFilterForm(request.GET or None)
    products = Product.objects.select_related("category", "preferred_supplier")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            products = products.filter(Q(sku__icontains=q) | Q(name__icontains=q))
        if form.cleaned_data["category"]:
            products = products.filter(category=form.cleaned_data["category"])
        if form.cleaned_data["stock"]:
            products = products.with_stock_status(form.cleaned_data["stock"])
        products = _filter_status(products, form.cleaned_data["status"])
    products, sort = apply_sort(request, products, PRODUCT_SORTS, "sku")
    return render(
        request,
        "catalog/product_list.html",
        {
            "page": paginate(request, products),
            "filter_form": form,
            "sort": sort,
            "can_create": can(request.user, "product.create"),
        },
    )


def _warn_if_below_cost(request, product):
    if product.is_selling_below_cost:
        messages.warning(request, f"Note: the selling price of {product.sku} is lower than its cost price.")


@require_permission("product.create")
def product_create(request):
    form = ProductForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            product = services.create_product(actor=request.user, data=form.cleaned_data, request=request)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Product {product.sku} created.")
            _warn_if_below_cost(request, product)
            return redirect("catalog:product_detail", pk=product.pk)
    return render(request, "catalog/product_form.html", {"form": form, "is_new": True})


@require_permission("product.view")
def product_detail(request, pk):
    product = get_object_or_404(Product.objects.select_related("category", "preferred_supplier", "created_by"), pk=pk)
    history = ActivityLog.objects.filter(entity_type="Product", entity_id=str(product.pk))[:10]
    movements = product.movements.select_related("product", "performed_by")[:8]
    return render(
        request,
        "catalog/product_detail.html",
        {
            "product": product,
            "history": history,
            "movements": movements,
            "can_issue": can(request.user, "stock.issue"),
            "can_adjust": can(request.user, "stock.adjust"),
            "can_update": can(request.user, "product.update"),
            "can_change_status": can(request.user, "product.deactivate"),
            "can_see_finance": can(request.user, "finance.view"),
            "balances": product.balances.filter(quantity__gt=0).select_related("warehouse").order_by("warehouse__name"),
        },
    )


@require_permission("product.update")
def product_update(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = ProductForm(request.POST or None, instance=product)
    if request.method == "POST" and form.is_valid():
        try:
            product = services.update_product(
                actor=request.user, product=product, data=form.cleaned_data, request=request
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Product {product.sku} updated.")
            _warn_if_below_cost(request, product)
            return redirect("catalog:product_detail", pk=product.pk)
    return render(request, "catalog/product_form.html", {"form": form, "product": product, "is_new": False})


@require_POST
@require_permission("product.deactivate")
def product_set_active(request, pk):
    product = get_object_or_404(Product, pk=pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_product_active(actor=request.user, product=product, active=active, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Product {product.sku} {'reactivated' if active else 'deactivated'}.")
    return redirect("catalog:product_detail", pk=product.pk)
