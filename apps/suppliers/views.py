from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, require_permission
from apps.core.exceptions import BusinessRuleError
from apps.core.listing import apply_sort
from apps.core.pagination import paginate

from . import services
from .forms import SupplierFilterForm, SupplierForm
from .models import Supplier

SORTS = {"code": "code", "name": "name", "contact": "contact_person", "products": "product_count"}


@require_permission("supplier.view")
def supplier_list(request):
    form = SupplierFilterForm(request.GET or None)
    suppliers = Supplier.objects.annotate(product_count=Count("preferred_products"))
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            suppliers = suppliers.filter(
                Q(code__icontains=q) | Q(name__icontains=q) | Q(contact_person__icontains=q) | Q(phone__icontains=q)
            )
        if form.cleaned_data["status"] == "active":
            suppliers = suppliers.filter(is_active=True)
        elif form.cleaned_data["status"] == "inactive":
            suppliers = suppliers.filter(is_active=False)
    suppliers, sort = apply_sort(request, suppliers, SORTS, "name")
    return render(
        request,
        "suppliers/supplier_list.html",
        {"page": paginate(request, suppliers), "filter_form": form, "sort": sort},
    )


@require_permission("supplier.manage")
def supplier_create(request):
    if request.method == "POST":
        form = SupplierForm(request.POST)
        if form.is_valid():
            supplier = services.create_supplier(actor=request.user, data=form.cleaned_data, request=request)
            messages.success(request, f"Supplier {supplier.code} created.")
            return redirect("suppliers:supplier_detail", pk=supplier.pk)
    else:
        form = SupplierForm(initial={"code": services.suggest_next_supplier_code()})
    return render(request, "suppliers/supplier_form.html", {"form": form, "is_new": True})


@require_permission("supplier.view")
def supplier_detail(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    products = supplier.preferred_products.select_related("category").order_by("sku")[:50]
    purchase_orders = supplier.purchase_orders.order_by("-created_at")[:10]
    return render(
        request,
        "suppliers/supplier_detail.html",
        {
            "supplier": supplier,
            "products": products,
            "purchase_orders": purchase_orders,
            "can_manage": can(request.user, "supplier.manage"),
            "can_change_status": can(request.user, "supplier.deactivate"),
        },
    )


@require_permission("supplier.manage")
def supplier_update(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == "POST":
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            services.update_supplier(actor=request.user, supplier=supplier, data=form.cleaned_data, request=request)
            messages.success(request, f"Supplier {supplier.code} updated.")
            return redirect("suppliers:supplier_detail", pk=supplier.pk)
    else:
        form = SupplierForm(instance=supplier)
    return render(request, "suppliers/supplier_form.html", {"form": form, "supplier": supplier, "is_new": False})


@require_POST
@require_permission("supplier.deactivate")
def supplier_set_active(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_supplier_active(actor=request.user, supplier=supplier, active=active, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Supplier {supplier.code} {'reactivated' if active else 'deactivated'}.")
    return redirect("suppliers:supplier_detail", pk=supplier.pk)
