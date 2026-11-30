"""/api/v1/… — see docs/12-api-guide.md and the Postman collection in docs/postman/."""

from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

app_name = "api"

router = SimpleRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("suppliers", views.SupplierViewSet, basename="supplier")
router.register("stock/movements", views.StockMovementViewSet, basename="movement")
router.register("purchase-orders", views.PurchaseOrderViewSet, basename="po")

urlpatterns = [
    path("auth/token/", views.TokenView.as_view(), name="token"),
    path("auth/logout/", views.TokenLogoutView.as_view(), name="logout"),
    path("me/", views.MeView.as_view(), name="me"),
    *router.urls,
]
