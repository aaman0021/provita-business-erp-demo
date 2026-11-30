from django.urls import path

from apps.core.crud import master_urls

from . import views
from .masters import AccountGroupMaster, AccountMaster, BankAccountTypeMaster, VoucherTypeMaster

app_name = "accounting"

urlpatterns = [
    path("vouchers/", views.voucher_list, name="voucher_list"),
    path("vouchers/new/", views.voucher_create, name="voucher_create"),
    path("vouchers/<int:pk>/", views.voucher_detail, name="voucher_detail"),
    path("vouchers/<int:pk>/post/", views.voucher_post, name="voucher_post"),
    path("vouchers/<int:pk>/reverse/", views.voucher_reverse, name="voucher_reverse"),
    path("vouchers/<int:pk>/delete/", views.voucher_delete, name="voucher_delete"),
    *master_urls(AccountMaster, AccountGroupMaster, VoucherTypeMaster, BankAccountTypeMaster, namespace="accounting"),
]
