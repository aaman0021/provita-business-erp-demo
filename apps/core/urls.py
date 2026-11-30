from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("modules/<slug:key>/", views.module_dashboard, name="module"),
]
