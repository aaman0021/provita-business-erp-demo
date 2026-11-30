from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("masters/", include("apps.catalog.urls")),
    path("masters/suppliers/", include("apps.suppliers.urls")),
    path("masters/", include("apps.masterdata.urls")),
    path("inventory/requisitions/", include("apps.requisitions.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("procurement/", include("apps.purchasing.urls")),
    path("accounting/", include("apps.accounting.urls")),
    path("sales/", include("apps.sales.urls")),
    path("transport/", include("apps.transport.urls")),
    path("distribution/", include("apps.distribution.urls")),
    path("support/", include("apps.support.urls")),
    path("reports/", include("apps.reports.urls")),
    path("api/v1/", include("apps.api.urls")),
]

# Django's own admin site: developer/superuser access only (doc 03 §3.9).
if getattr(settings, "ADMIN_SITE_ENABLED", True):
    urlpatterns.append(path("django-admin/", admin.site.urls))

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
