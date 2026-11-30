"""REST API v1 (Phase 3). Thin views: every change goes through the same service functions as the web
screens, so the business rules, permissions, row locks and the activity log are identical.
"""

from django.contrib.auth.models import update_last_login
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.fields import DateField
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.forms import GENERIC_LOGIN_ERROR, EmployeeLoginForm
from apps.accounts.permissions import PERMISSIONS, can
from apps.catalog.models import Product
from apps.inventory import services as stock_services
from apps.inventory.models import StockMovement
from apps.purchasing import services as po_services
from apps.purchasing.models import PurchaseOrder
from apps.suppliers.models import Supplier

from . import serializers as s
from .permissions import HasAction

# --- Authentication -----------------------------------------------------------------------------


class TokenView(APIView):
    """POST {employee_id, password} -> {token}. Uses the web login form, so the same lockout after
    repeated failures, the same generic error message and the same activity-log entries apply.
    DELETE (with the token) logs the client out by deleting the token."""

    authentication_classes = []  # a stale or wrong token must not block getting a new one
    permission_classes = [AllowAny]

    def post(self, request):
        data = s.TokenRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        form = EmployeeLoginForm(
            request._request,
            data={"username": data.validated_data["employee_id"], "password": data.validated_data["password"]},
        )
        if not form.is_valid():
            return Response({"detail": GENERIC_LOGIN_ERROR}, status=status.HTTP_401_UNAUTHORIZED)
        user = form.get_user()
        update_last_login(None, user)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "employee_id": user.employee_id, "role": user.role})


class TokenLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """Who am I, and which actions may I perform? Useful for API clients."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        return Response(
            {
                "employee_id": user.employee_id,
                "full_name": user.full_name,
                "role": user.role,
                "permissions": sorted(code for code in PERMISSIONS if can(user, code)),
            }
        )


# --- Master data --------------------------------------------------------------------------------


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    """Products with their current stock. Filters: ?q=, ?category=<id>, ?stock=OK|LOW|OUT, ?active=all."""

    serializer_class = s.ProductSerializer
    permission_classes = [HasAction]
    required_permissions = {"list": "product.view", "retrieve": "product.view"}

    def get_queryset(self):
        products = Product.objects.select_related("category", "preferred_supplier").order_by("sku")
        params = self.request.query_params
        if params.get("active") != "all":
            products = products.filter(is_active=True)
        if q := (params.get("q") or "").strip()[:100]:
            products = products.filter(Q(sku__icontains=q) | Q(name__icontains=q))
        if (category := params.get("category", "")).isdigit():
            products = products.filter(category_id=int(category))
        if stock := params.get("stock"):
            products = products.with_stock_status(stock.upper())
        return products


class SupplierViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.SupplierSerializer
    permission_classes = [HasAction]
    required_permissions = {"list": "supplier.view", "retrieve": "supplier.view"}

    def get_queryset(self):
        suppliers = Supplier.objects.order_by("code")
        if self.request.query_params.get("active") != "all":
            suppliers = suppliers.filter(is_active=True)
        if q := (self.request.query_params.get("q") or "").strip()[:100]:
            suppliers = suppliers.filter(Q(code__icontains=q) | Q(name__icontains=q))
        return suppliers


# --- Stock ---------------------------------------------------------------------------------------


class StockMovementViewSet(viewsets.ReadOnlyModelViewSet):
    """The stock ledger (read-only; movements can never be changed). Filters: ?product=<id>, ?type=,
    ?date_from=YYYY-MM-DD, ?date_to=YYYY-MM-DD. Actions: POST issue/, POST adjust/."""

    serializer_class = s.StockMovementSerializer
    permission_classes = [HasAction]
    required_permissions = {
        "list": "stock.view",
        "retrieve": "stock.view",
        "issue": "stock.issue",
        "adjust": "stock.adjust",
    }

    def get_queryset(self):
        movements = StockMovement.objects.select_related("product", "performed_by", "warehouse").order_by(
            "-created_at", "-id"
        )
        params = self.request.query_params
        if (product := params.get("product", "")).isdigit():
            movements = movements.filter(product_id=int(product))
        if kind := params.get("type"):
            movements = movements.filter(movement_type=kind.upper())
        for name, lookup in (("date_from", "created_at__date__gte"), ("date_to", "created_at__date__lte")):
            if value := params.get(name):
                try:
                    movements = movements.filter(**{lookup: DateField().to_internal_value(value)})
                except ValidationError as exc:
                    raise ValidationError({name: exc.detail}) from exc
        return movements

    def _created(self, movement):
        return Response(s.StockMovementSerializer(movement, context={"request": self.request}).data, status=201)

    @action(detail=False, methods=["post"])
    def issue(self, request):
        data = s.StockIssueSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        movement = stock_services.issue_stock(actor=request.user, request=request._request, **data.validated_data)
        return self._created(movement)

    @action(detail=False, methods=["post"])
    def adjust(self, request):
        data = s.StockAdjustSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        movement = stock_services.adjust_stock(actor=request.user, request=request._request, **data.validated_data)
        return self._created(movement)


# --- Purchase orders ---------------------------------------------------------------------------


class PurchaseOrderViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Purchase orders with their lines. Filters: ?status=, ?supplier=<id>.
    Workflow: POST {id}/submit/, approve/, reject/ {reason}, cancel/ {reason}, close/ {reason},
    receive/ {received_date, lines: [{line, quantity}], delivery details}."""

    serializer_class = s.PurchaseOrderSerializer
    permission_classes = [HasAction]
    required_permissions = {
        "list": "purchase.view",
        "retrieve": "purchase.view",
        "create": "purchase.create",
        "submit": "purchase.submit",
        "approve": "purchase.approve",
        "reject": "purchase.approve",
        "cancel": "purchase.cancel",
        "close": "purchase.close",
        "receive": "purchase.receive",
    }

    def get_queryset(self):
        orders = PurchaseOrder.objects.select_related("supplier", "created_by").prefetch_related("lines__product")
        params = self.request.query_params
        if status_filter := params.get("status"):
            orders = orders.filter(status=status_filter.upper())
        if (supplier := params.get("supplier", "")).isdigit():
            orders = orders.filter(supplier_id=int(supplier))
        return orders.order_by("-created_at", "-id")

    def _po_response(self, po, code=200):
        po = self.get_queryset().get(pk=po.pk)
        return Response(s.PurchaseOrderSerializer(po, context={"request": self.request}).data, status=code)

    def create(self, request, *args, **kwargs):
        data = s.POCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        po = po_services.create_po(
            actor=request.user,
            supplier=values["supplier"],
            order_date=values["order_date"],
            expected_date=values.get("expected_date"),
            notes=values.get("notes", ""),
            lines=[dict(line) for line in values["lines"]],
            request=request._request,
        )
        return self._po_response(po, 201)

    def _transition(self, request, pk, service, needs_reason=False):
        po = get_object_or_404(PurchaseOrder, pk=pk)
        kwargs = {"actor": request.user, "po": po, "request": request._request}
        if needs_reason:
            reason = s.ReasonSerializer(data=request.data)
            reason.is_valid(raise_exception=True)
            kwargs["reason"] = reason.validated_data["reason"]
        return self._po_response(service(**kwargs))

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        return self._transition(request, pk, po_services.submit_po)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._transition(request, pk, po_services.approve_po)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._transition(request, pk, po_services.reject_po, needs_reason=True)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._transition(request, pk, po_services.cancel_po, needs_reason=True)

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        return self._transition(request, pk, po_services.close_po, needs_reason=True)

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        po = get_object_or_404(PurchaseOrder, pk=pk)
        data = s.ReceiveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        lines = values.pop("lines")
        line_ids = [line["line"] for line in lines]
        if len(line_ids) != len(set(line_ids)):
            raise ValidationError({"lines": "Each purchase-order line may appear only once."})
        receipt = po_services.receive_goods(
            actor=request.user,
            po=po,
            quantities={line["line"]: line["quantity"] for line in lines},
            request=request._request,
            **values,
        )
        return Response(s.GoodsReceiptSerializer(receipt).data, status=status.HTTP_201_CREATED)
