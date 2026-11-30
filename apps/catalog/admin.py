from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import Category, Product


@admin.register(Category)
class CategoryAdmin(ReadOnlyAdmin):
    list_display = ("name", "is_active")


@admin.register(Product)
class ProductAdmin(ReadOnlyAdmin):
    list_display = ("sku", "name", "category", "quantity_on_hand", "is_active")
    search_fields = ("sku", "name")
