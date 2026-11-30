from django.urls import path

from apps.core.crud import master_urls

from . import views
from .masters import CustomerMaster, SalesPriceMaster

app_name = "sales"

urlpatterns = [
    path("bookings/", views.booking_list, name="booking_list"),
    path("bookings/new/", views.booking_create, name="booking_create"),
    path("bookings/<int:pk>/cancel/", views.booking_cancel, name="booking_cancel"),
    path("bookings/<int:pk>/order/", views.booking_order, name="booking_order"),
    path("bookings/distribution/", views.distribution, name="distribution"),
    path("orders/feed/", views.feed_orders, name="feed_orders"),
    path("orders/doc/", views.doc_orders, name="doc_orders"),
    path("orders/new/", views.order_create, name="order_create"),
    path("orders/<int:pk>/", views.order_detail, name="order_detail"),
    path("orders/<int:pk>/submit/", views.order_submit, name="order_submit"),
    path("orders/<int:pk>/approve/", views.order_approve, name="order_approve"),
    path("orders/<int:pk>/reject/", views.order_reject, name="order_reject"),
    path("orders/<int:pk>/cancel/", views.order_cancel, name="order_cancel"),
    path("orders/<int:order_pk>/deliver/", views.delivery_create, name="delivery_create"),
    path("deliveries/", views.delivery_list, name="delivery_list"),
    path("deliveries/<int:pk>/", views.delivery_detail, name="delivery_detail"),
    path("deliveries/<int:delivery_pk>/invoice/", views.invoice_create, name="invoice_create"),
    path("invoices/", views.invoice_list, name="invoice_list"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<int:pk>/receipt/", views.receipt_create, name="receipt_create"),
    *master_urls(CustomerMaster, SalesPriceMaster, namespace="sales"),
]
