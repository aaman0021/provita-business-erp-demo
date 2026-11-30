from django import forms
from django.db.models import Q

from apps.core.forms import BootstrapFormMixin
from apps.suppliers.models import Supplier

from .models import Category, ItemGroup, Product, StockStatus


class CategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["item_group", "name", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        groups = ItemGroup.objects.filter(is_active=True)
        if self.instance.item_group_id:  # keep the current group selectable even if it was deactivated
            groups = ItemGroup.objects.filter(Q(is_active=True) | Q(pk=self.instance.item_group_id))
        self.fields["item_group"].queryset = groups
        self.fields["item_group"].empty_label = "— No group —"


class ProductForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        # Explicit list — quantity_on_hand, is_active and created_by can never be posted (SEC-03, BR-03).
        fields = [
            "sku",
            "name",
            "category",
            "unit",
            "cost_price",
            "selling_price",
            "reorder_level",
            "preferred_supplier",
            "description",
        ]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        labels = {"cost_price": "Cost price (৳)", "selling_price": "Selling price (৳)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only active categories/suppliers can be chosen; keep the current one so editing still works.
        current = self.instance if self.instance.pk else None
        category_q = Q(is_active=True)
        supplier_q = Q(is_active=True)
        if current:
            category_q |= Q(pk=current.category_id)
            if current.preferred_supplier_id:
                supplier_q |= Q(pk=current.preferred_supplier_id)
        self.fields["category"].queryset = Category.objects.filter(category_q)
        self.fields["preferred_supplier"].queryset = Supplier.objects.filter(supplier_q)
        self.fields["preferred_supplier"].empty_label = "— None —"
        for name in ("cost_price", "selling_price"):
            self.fields[name].widget.attrs.update({"min": "0", "step": "0.01"})
        self.fields["reorder_level"].widget.attrs.update({"min": "0"})

    def clean_sku(self):
        return (self.cleaned_data.get("sku") or "").strip().upper()


class ProductFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    category = forms.ModelChoiceField(required=False, queryset=Category.objects.all(), empty_label="All categories")
    stock = forms.ChoiceField(required=False, choices=[("", "Any stock level"), *StockStatus.choices])
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses"), ("active", "Active"), ("inactive", "Inactive")]
    )


class CategoryFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses"), ("active", "Active"), ("inactive", "Inactive")]
    )
