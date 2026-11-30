from django.urls import path

from apps.core.crud import master_urls

from . import doc_views, views
from .masters import WarehouseMaster

app_name = "inventory"

urlpatterns = [
    path("", views.stock_levels, name="stock_levels"),
    path("issue/", views.stock_issue, name="stock_issue"),
    path("adjust/", views.stock_adjust, name="stock_adjust"),
    path("ledger/", views.stock_ledger, name="stock_ledger"),
    *master_urls(WarehouseMaster, namespace="inventory"),
    path("transfers/", doc_views.transfer_list, name="transfer_list"),
    path("transfers/new/", doc_views.transfer_create, name="transfer_create"),
    path("transfers/<int:pk>/", doc_views.transfer_detail, name="transfer_detail"),
    path("transfers/<int:pk>/approve/", doc_views.transfer_decide, {"decision": "approve"}, name="transfer_approve"),
    path("transfers/<int:pk>/reject/", doc_views.transfer_decide, {"decision": "reject"}, name="transfer_reject"),
    path("putaway/", doc_views.putaway_list, name="putaway_list"),
    path("putaway/new/", doc_views.putaway_create, name="putaway_create"),
    path("damages/", doc_views.damage_list, name="damage_list"),
    path("damages/new/", doc_views.damage_create, name="damage_create"),
    path("damages/<int:pk>/", doc_views.damage_detail, name="damage_detail"),
    path("damages/<int:pk>/approve/", doc_views.damage_decide, {"decision": "approve"}, name="damage_approve"),
    path("damages/<int:pk>/reject/", doc_views.damage_decide, {"decision": "reject"}, name="damage_reject"),
]
