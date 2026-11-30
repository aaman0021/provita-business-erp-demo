from django.urls import path

from . import procurement_views as pv
from . import views

app_name = "purchasing"

urlpatterns = [
    path("orders/", views.po_list, name="po_list"),
    path("orders/approvals/", views.po_approvals, name="po_approvals"),
    path("orders/new/", views.po_create, name="po_create"),
    path("orders/<int:pk>/", views.po_detail, name="po_detail"),
    path("orders/<int:pk>/edit/", views.po_update, name="po_update"),
    path("orders/<int:pk>/delete/", views.po_delete, name="po_delete"),
    path("orders/<int:pk>/submit/", views.po_submit, name="po_submit"),
    path("orders/<int:pk>/approve/", views.po_approve, name="po_approve"),
    path("orders/<int:pk>/reject/", views.po_reject, name="po_reject"),
    path("orders/<int:pk>/revise/", views.po_revise, name="po_revise"),
    path("orders/<int:pk>/cancel/", views.po_cancel, name="po_cancel"),
    path("orders/<int:pk>/close/", views.po_close, name="po_close"),
    path("orders/<int:pk>/receive/", views.grn_create, name="grn_create"),
    path("receipts/", views.grn_list, name="grn_list"),
    path("receipts/<int:pk>/", views.grn_detail, name="grn_detail"),
    # Week 2: requisitions, comparative statements, invoices, payments
    path("requisitions/", pv.pr_list, name="pr_list"),
    path("requisitions/new/", pv.pr_create, name="pr_create"),
    path("requisitions/<int:pk>/", pv.pr_detail, name="pr_detail"),
    path("requisitions/<int:pk>/submit/", pv.pr_submit, name="pr_submit"),
    path("requisitions/<int:pk>/approve/", pv.pr_approve, name="pr_approve"),
    path("requisitions/<int:pk>/reject/", pv.pr_reject, name="pr_reject"),
    path("requisitions/<int:pk>/cancel/", pv.pr_cancel, name="pr_cancel"),
    path("requisitions/<int:pr_pk>/compare/", pv.cs_create, name="cs_create"),
    path("statements/", pv.cs_list, name="cs_list"),
    path("statements/<int:pk>/", pv.cs_detail, name="cs_detail"),
    path("statements/<int:pk>/quote/", pv.cs_quote, name="cs_quote"),
    path("statements/<int:pk>/choose/", pv.cs_choose, name="cs_choose"),
    path("invoices/", pv.pi_list, name="pi_list"),
    path("invoices/new/<int:grn_pk>/", pv.pi_create, name="pi_create"),
    path("invoices/<int:pk>/", pv.pi_detail, name="pi_detail"),
    path("payments/", pv.sp_list, name="sp_list"),
    path("payments/new/<int:supplier_pk>/", pv.sp_create, name="sp_create"),
    path("payments/<int:pk>/", pv.sp_detail, name="sp_detail"),
]
