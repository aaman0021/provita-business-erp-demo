from django.urls import path

from . import (
    definitions,  # noqa: F401  (make sure every report is registered)
    views,
)
from .framework import REPORTS

app_name = "reports"

# /reports/low-stock/ and /reports/low-stock/export/ for every registered report.
urlpatterns = [
    path("inventory/", views.category_view, {"category": "inventory"}, name="inventory_reports"),
    path("master/", views.category_view, {"category": "master"}, name="master_reports"),
    path("account/", views.category_view, {"category": "account"}, name="account_reports"),
    path("transport/", views.category_view, {"category": "transport"}, name="transport_reports"),
]
for _key in REPORTS:
    _slug = _key.replace("_", "-")
    urlpatterns += [
        path(f"{_slug}/", views.report_view, {"key": _key}, name=_key),
        path(f"{_slug}/export/", views.report_export, {"key": _key}, name=f"{_key}_export"),
    ]
