from django.urls import path

from . import views

app_name = "distribution"

urlpatterns = [
    path("trips/", views.trip_list, name="trip_list"),
    path("trips/new/", views.trip_create, name="trip_create"),
    path("trips/<int:pk>/", views.trip_detail, name="trip_detail"),
    path("trips/<int:pk>/assign/", views.trip_assign, name="trip_assign"),
    path("trips/<int:pk>/dispatch/", views.trip_dispatch, name="trip_dispatch"),
    path("trips/<int:pk>/complete/", views.trip_complete, name="trip_complete"),
    path("trips/<int:pk>/cancel/", views.trip_cancel, name="trip_cancel"),
    path("trips/<int:pk>/bill/", views.bill_create, name="bill_create"),
    path("vehicles/", views.vehicle_board, name="vehicle_board"),
    path("trip-bills/", views.bill_list, name="bill_list"),
]
