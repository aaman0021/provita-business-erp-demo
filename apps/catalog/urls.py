from django.urls import path

from apps.core.crud import master_urls

from . import views
from .masters import ItemGroupMaster

app_name = "catalog"

urlpatterns = [
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_update, name="category_update"),
    path("categories/<int:pk>/status/", views.category_set_active, name="category_set_active"),
    path("products/", views.product_list, name="product_list"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_update, name="product_update"),
    path("products/<int:pk>/status/", views.product_set_active, name="product_set_active"),
    *master_urls(ItemGroupMaster, namespace="catalog"),
]
