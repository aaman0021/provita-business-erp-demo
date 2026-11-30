from django.urls import path

from apps.core.crud import master_urls

from . import views
from .masters import TransportEmployeeMaster, VehicleMaster, VehicleTypeMaster

app_name = "transport"

urlpatterns = [
    path("schedule/", views.schedule_list, name="schedule_list"),
    path("schedule/new/", views.schedule_create, name="schedule_create"),
    path("schedule/<int:pk>/cancel/", views.schedule_cancel, name="schedule_cancel"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/new/", views.expense_create, name="expense_create"),
    path("rent/", views.rent_list, name="rent_list"),
    path("rent/new/", views.rent_create, name="rent_create"),
    *master_urls(VehicleMaster, VehicleTypeMaster, TransportEmployeeMaster, namespace="transport"),
]
