"""The reports (Phase 3). Each one reads data only; nothing here changes records."""

from datetime import timedelta
from decimal import Decimal

from django import forms
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl_codes
from apps.accounting.models import DEBIT_NATURE, POSTED_STATUSES, Account, VoucherLine, VoucherType
from apps.accounting.services import account as gl_account
from apps.accounts.permissions import can
from apps.audit.models import SECURITY_ACTIONS, Action, ActivityLog
from apps.catalog.models import Category, Product, StockStatus
from apps.distribution.models import Trip, TripBill, TripStatus
from apps.inventory.models import MovementType, Reason, StockMovement
from apps.masterdata.models import Bank
from apps.purchasing.models import OPEN_STATUSES, POStatus, PurchaseOrderLine
from apps.sales.models import Customer, DeliveryLine, OrderKind, SalesInvoice
from apps.suppliers.models import Supplier
from apps.transport.models import DOCUMENTS as VEHICLE_DOCUMENTS
from apps.transport.models import TransportEmployee, Vehicle

from .framework import Column, Link, Report, ReportFilterForm, Status, Total, register

MAX_RANGE_DAYS = 366
DATE_WIDGET = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _last_days(days: int) -> dict:
    today = timezone.localdate()
    return {"date_from": today - timedelta(days=days - 1), "date_to": today}


class DateRangeForm(ReportFilterForm):
    date_from = forms.DateField(label="From", widget=DATE_WIDGET)
    date_to = forms.DateField(label="To", widget=DATE_WIDGET)

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and (end - start).days >= MAX_RANGE_DAYS:
            raise forms.ValidationError(f"Choose a period of at most {MAX_RANGE_DAYS} days.")
        return cleaned


def _money(expression):
    return ExpressionWrapper(expression, output_field=DecimalField(max_digits=18, decimal_places=2))


# --- Low stock --------------------------------------------------------------------------------


class LowStockForm(ReportFilterForm):
    level = forms.ChoiceField(
        required=False,
        label="Stock level",
        choices=[
            ("", "Low and out of stock"),
            (StockStatus.LOW, "Low stock only"),
            (StockStatus.OUT, "Out of stock only"),
        ],
    )
    category = forms.ModelChoiceField(required=False, queryset=Category.objects.all(), empty_label="All categories")
    supplier = forms.ModelChoiceField(
        required=False, queryset=Supplier.objects.all(), empty_label="All preferred suppliers"
    )


@register
class LowStockReport(Report):
    key = "low_stock"
    category = "inventory"
    title = "Low stock"
    description = "Active products at or below their reorder level, with the quantity needed to get back to it."
    icon = "bi-exclamation-triangle"
    accent = "amber"
    permission = "report.low_stock"
    noun, noun_plural = "product", "products"
    form_class = LowStockForm
    columns = (
        Column("sku", "SKU", "link"),
        Column("name", "Product"),
        Column("category", "Category", wide_only=True),
        Column("supplier", "Preferred supplier", wide_only=True),
        Column("on_hand", "On hand", "num"),
        Column("reorder_level", "Reorder level", "num"),
        Column("shortfall", "Needed", "num"),
        Column("unit", "Unit"),
        Column("status", "Status", "status"),
    )

    def queryset(self, filters, user):
        products = Product.objects.filter(is_active=True).select_related("category", "preferred_supplier")
        level = filters.get("level")
        if level:
            products = products.with_stock_status(level)
        else:
            products = products.with_stock_status(StockStatus.OUT) | products.with_stock_status(StockStatus.LOW)
        if filters.get("category"):
            products = products.filter(category=filters["category"])
        if filters.get("supplier"):
            products = products.filter(preferred_supplier=filters["supplier"])
        return products.order_by("quantity_on_hand", "sku")

    def row(self, p):
        return {
            "sku": Link(p.sku, reverse("catalog:product_detail", args=[p.pk])),
            "name": p.name,
            "category": p.category.name,
            "supplier": p.preferred_supplier.name if p.preferred_supplier else "",
            "on_hand": p.quantity_on_hand,
            "reorder_level": p.reorder_level,
            "shortfall": max(p.reorder_level - p.quantity_on_hand, 0),
            "unit": p.get_unit_display(),
            "status": Status(p.stock_status, p.stock_status_label),
        }

    def totals(self, products, filters, user):
        out = products.filter(quantity_on_hand=0).count()
        total = products.count()
        return [
            Total("Products to reorder", total, accent="amber", icon="bi-exclamation-triangle"),
            Total("Out of stock", out, accent="red", icon="bi-x-circle"),
            Total("Low stock", total - out, accent="amber", icon="bi-arrow-down-circle"),
        ]


# --- Stock movements -------------------------------------------------------------------------


class MovementsForm(DateRangeForm):
    q = forms.CharField(
        required=False, max_length=100, label="Product", widget=forms.TextInput(attrs={"placeholder": "SKU or name"})
    )
    movement_type = forms.ChoiceField(required=False, label="Type", choices=[("", "All types"), *MovementType.choices])
    reason = forms.ChoiceField(required=False, choices=[("", "All reasons"), *Reason.choices])


@register
class MovementsReport(Report):
    key = "movements"
    category = "inventory"
    title = "Stock movements"
    description = "Every stock movement in a period, with units in, units out and the net change."
    icon = "bi-arrow-left-right"
    accent = "crimson"
    permission = "report.movements"
    noun, noun_plural = "movement", "movements"
    form_class = MovementsForm
    columns = (
        Column("when", "Date", "datetime"),
        Column("reference", "Ref."),
        Column("sku", "SKU", "link"),
        Column("product", "Product", wide_only=True),
        Column("type", "Type", "status"),
        Column("reason", "Reason", wide_only=True),
        Column("quantity", "Quantity", "num"),
        Column("balance_after", "Balance after", "num"),
        Column("by", "By"),
        Column("note", "Note", wide_only=True),
    )

    def default_filters(self):
        return _last_days(30)

    def queryset(self, filters, user):
        movements = StockMovement.objects.select_related("product", "performed_by").filter(
            created_at__date__gte=filters["date_from"], created_at__date__lte=filters["date_to"]
        )
        q = (filters.get("q") or "").strip()
        if q:
            movements = movements.filter(Q(product__sku__icontains=q) | Q(product__name__icontains=q))
        if filters.get("movement_type"):
            movements = movements.filter(movement_type=filters["movement_type"])
        if filters.get("reason"):
            movements = movements.filter(reason=filters["reason"])
        return movements.order_by("-created_at", "-id")

    def row(self, m):
        return {
            "when": m.created_at,
            "reference": m.reference,
            "sku": Link(m.product.sku, reverse("catalog:product_detail", args=[m.product_id])),
            "product": m.product.name,
            "type": Status(m.movement_type, m.get_movement_type_display()),
            "reason": m.get_reason_display(),
            "quantity": m.quantity,
            "balance_after": m.balance_after,
            "by": m.performed_by.employee_id,
            "note": m.note,
        }

    def totals(self, movements, filters, user):
        sums = movements.aggregate(
            count=Count("id"),
            units_in=Sum("quantity", filter=Q(quantity__gt=0)),
            units_out=Sum("quantity", filter=Q(quantity__lt=0)),
        )
        units_in, units_out = sums["units_in"] or 0, -(sums["units_out"] or 0)
        return [
            Total("Movements", sums["count"], accent="crimson", icon="bi-arrow-left-right"),
            Total("Units in", units_in, accent="emerald", icon="bi-box-arrow-in-down"),
            Total("Units out", units_out, accent="amber", icon="bi-box-arrow-up"),
            Total("Net change", units_in - units_out, accent="violet", icon="bi-plus-slash-minus"),
        ]


# --- Stock valuation ------------------------------------------------------------------------


class ValuationForm(ReportFilterForm):
    category = forms.ModelChoiceField(required=False, queryset=Category.objects.all(), empty_label="All categories")
    include_zero = forms.BooleanField(required=False, label="Include products with no stock")


@register
class ValuationReport(Report):
    key = "valuation"
    category = "inventory"
    title = "Stock valuation"
    description = "Value of the stock on hand at each product's cost price (decision D5), by category."
    icon = "bi-cash-coin"
    accent = "emerald"
    permission = "report.valuation"
    noun, noun_plural = "product", "products"
    form_class = ValuationForm
    columns = (
        Column("category", "Category"),
        Column("sku", "SKU", "link"),
        Column("name", "Product", wide_only=True),
        Column("on_hand", "On hand", "num"),
        Column("unit", "Unit"),
        Column("cost_price", "Cost price", "money"),
        Column("value", "Value", "money"),
    )

    def queryset(self, filters, user):
        products = (
            Product.objects.filter(is_active=True)
            .select_related("category")
            .annotate(value=_money(F("cost_price") * F("quantity_on_hand")))
        )
        if not filters.get("include_zero"):
            products = products.filter(quantity_on_hand__gt=0)
        if filters.get("category"):
            products = products.filter(category=filters["category"])
        return products.order_by("category__name", "sku")

    def row(self, p):
        return {
            "category": p.category.name,
            "sku": Link(p.sku, reverse("catalog:product_detail", args=[p.pk])),
            "name": p.name,
            "on_hand": p.quantity_on_hand,
            "unit": p.get_unit_display(),
            "cost_price": p.cost_price,
            "value": p.value,
        }

    def totals(self, products, filters, user):
        total = products.aggregate(v=Sum("value"))["v"] or Decimal("0.00")
        top = products.values("category__name").annotate(v=Sum("value")).order_by("-v", "category__name").first()
        result = [
            Total("Total stock value", total, kind="money", accent="emerald", icon="bi-cash-coin"),
            Total("Products", products.count(), accent="violet", icon="bi-box-seam"),
        ]
        if top and top["v"]:
            result.append(
                Total(f"Largest: {top['category__name']}", top["v"], kind="money", accent="teal", icon="bi-tags")
            )
        return result


# --- Purchase summary -----------------------------------------------------------------------

PURCHASE_SCOPE = [
    ("committed", "Approved and later (excludes drafts, rejected and cancelled)"),
    ("open", "Still open (submitted, approved, partly received)"),
    ("all", "All statuses"),
]
COMMITTED_STATUSES = (
    POStatus.APPROVED,
    POStatus.PARTIALLY_RECEIVED,
    POStatus.RECEIVED,
    POStatus.CLOSED,
)


class PurchasesForm(DateRangeForm):
    scope = forms.ChoiceField(label="Orders", choices=PURCHASE_SCOPE, initial="committed")
    supplier = forms.ModelChoiceField(required=False, queryset=Supplier.objects.all(), empty_label="All suppliers")


@register
class PurchasesReport(Report):
    key = "purchases"
    category = "procurement"
    title = "Purchase summary"
    description = "Purchase orders by supplier for a period (by order date): ordered, received and still outstanding."
    icon = "bi-graph-up"
    accent = "amber"
    permission = "report.purchases"
    noun, noun_plural = "supplier", "suppliers"
    form_class = PurchasesForm
    columns = (
        Column("code", "Code"),
        Column("supplier", "Supplier", "link"),
        Column("orders", "Orders", "num"),
        Column("ordered", "Ordered value", "money"),
        Column("received", "Received value", "money"),
        Column("outstanding", "Outstanding (open orders)", "money"),
    )

    def default_filters(self):
        today = timezone.localdate()
        return {"date_from": today.replace(day=1) - timedelta(days=60), "date_to": today, "scope": "committed"}

    def _lines(self, filters):
        lines = PurchaseOrderLine.objects.filter(
            purchase_order__order_date__gte=filters["date_from"], purchase_order__order_date__lte=filters["date_to"]
        )
        scope = filters.get("scope") or "committed"
        if scope == "committed":
            lines = lines.filter(purchase_order__status__in=COMMITTED_STATUSES)
        elif scope == "open":
            lines = lines.filter(purchase_order__status__in=OPEN_STATUSES)
        if filters.get("supplier"):
            lines = lines.filter(purchase_order__supplier=filters["supplier"])
        return lines

    def queryset(self, filters, user):
        return list(
            self._lines(filters)
            .values("purchase_order__supplier_id", "purchase_order__supplier__code", "purchase_order__supplier__name")
            .annotate(
                orders=Count("purchase_order", distinct=True),
                ordered=Sum(_money(F("quantity_ordered") * F("unit_cost"))),
                received=Sum(_money(F("quantity_received") * F("unit_cost"))),
                outstanding=Sum(
                    _money((F("quantity_ordered") - F("quantity_received")) * F("unit_cost")),
                    filter=Q(purchase_order__status__in=OPEN_STATUSES),
                ),
            )
            .order_by("-ordered", "purchase_order__supplier__name")
        )

    def row(self, r):
        supplier_url = reverse("suppliers:supplier_detail", args=[r["purchase_order__supplier_id"]])
        return {
            "code": r["purchase_order__supplier__code"],
            "supplier": Link(r["purchase_order__supplier__name"], supplier_url),
            "orders": r["orders"],
            "ordered": r["ordered"] or Decimal("0.00"),
            "received": r["received"] or Decimal("0.00"),
            "outstanding": r["outstanding"] or Decimal("0.00"),
        }

    def totals(self, rows, filters, user):
        orders = self._lines(filters).values("purchase_order").distinct().count()

        def total(key):
            return sum((r[key] or Decimal("0.00") for r in rows), Decimal("0.00"))

        return [
            Total("Orders", orders, accent="amber", icon="bi-receipt"),
            Total("Ordered value", total("ordered"), kind="money", accent="violet", icon="bi-cart-check"),
            Total("Received value", total("received"), kind="money", accent="emerald", icon="bi-box-seam"),
            Total("Outstanding", total("outstanding"), kind="money", accent="red", icon="bi-hourglass-split"),
        ]


# --- Activity log ------------------------------------------------------------------------------

# Entries about logins, accounts and HR records are security/HR data: Administrators only (doc 03 §3.7).
SECURITY_ENTITY_TYPES = ("User", "Employee")


class ActivityForm(DateRangeForm):
    q = forms.CharField(
        required=False,
        max_length=100,
        label="Search",
        widget=forms.TextInput(attrs={"placeholder": "Employee ID or record"}),
    )
    action = forms.ChoiceField(required=False, choices=[("", "All actions"), *Action.choices])


def _describe_changes(changes) -> str:
    if not isinstance(changes, dict):
        return ""
    parts = []
    for name, value in changes.items():
        if isinstance(value, list | tuple) and len(value) == 2:
            parts.append(f"{name}: {value[0] or '—'} → {value[1] or '—'}")
        else:
            parts.append(f"{name}: {value}")
    return "; ".join(parts)


@register
class ActivityReport(Report):
    key = "activity"
    category = "administration"
    title = "Activity log"
    description = "Who did what, and when. Entries are permanent: they cannot be changed or deleted."
    icon = "bi-journal-text"
    accent = "slate"
    permission = "audit.view_business"
    noun, noun_plural = "entry", "entries"
    form_class = ActivityForm
    columns = (
        Column("when", "When", "datetime"),
        Column("who", "Who"),
        Column("action", "Action"),
        Column("record_type", "Record type", wide_only=True),
        Column("record", "Record"),
        Column("changes", "Changes", wide_only=True),
    )

    def default_filters(self):
        return _last_days(30)

    def queryset(self, filters, user):
        entries = ActivityLog.objects.filter(
            created_at__date__gte=filters["date_from"], created_at__date__lte=filters["date_to"]
        )
        if not can(user, "audit.view_security"):
            entries = entries.exclude(action__in=SECURITY_ACTIONS).exclude(entity_type__in=SECURITY_ENTITY_TYPES)
        q = (filters.get("q") or "").strip()
        if q:
            entries = entries.filter(Q(actor_employee_id__icontains=q) | Q(entity_repr__icontains=q))
        if filters.get("action"):
            entries = entries.filter(action=filters["action"])
        return entries.order_by("-created_at", "-id")

    def row(self, e):
        return {
            "when": e.created_at,
            "who": e.actor_employee_id or "—",
            "action": e.get_action_display(),
            "record_type": e.entity_type,
            "record": e.entity_repr,
            "changes": _describe_changes(e.changes),
        }

    def totals(self, entries, filters, user):
        return [Total("Entries", entries.count(), accent="slate", icon="bi-journal-text")]


# --- Master reports (week 1): item list, supplier list, bank list ------------------------------------


class ItemListForm(ReportFilterForm):
    category = forms.ModelChoiceField(required=False, queryset=Category.objects.all(), empty_label="All categories")
    include_inactive = forms.BooleanField(required=False, label="Include inactive items")


@register
class ItemListReport(Report):
    key = "item_list"
    category = "master"
    title = "Item list"
    description = "Every item with its group, category, unit, preferred supplier and reorder level."
    icon = "bi-box-seam"
    accent = "teal"
    permission = "product.view"
    noun, noun_plural = "item", "items"
    form_class = ItemListForm
    columns = (
        Column("sku", "SKU", "link"),
        Column("name", "Item"),
        Column("group", "Item group", wide_only=True),
        Column("category", "Category"),
        Column("unit", "Unit"),
        Column("supplier", "Preferred supplier", wide_only=True),
        Column("reorder_level", "Reorder level", "num"),
        Column("status", "Status", "status"),
    )

    def queryset(self, filters, user):
        items = Product.objects.select_related("category__item_group", "preferred_supplier").order_by("sku")
        if not filters.get("include_inactive"):
            items = items.filter(is_active=True)
        if filters.get("category"):
            items = items.filter(category=filters["category"])
        return items

    def row(self, p):
        return {
            "sku": Link(p.sku, reverse("catalog:product_detail", args=[p.pk])),
            "name": p.name,
            "group": p.category.item_group.name if p.category.item_group_id else "",
            "category": p.category.name,
            "unit": p.get_unit_display(),
            "supplier": p.preferred_supplier.name if p.preferred_supplier else "",
            "reorder_level": p.reorder_level,
            "status": Status("ACTIVE" if p.is_active else "INACTIVE", "Active" if p.is_active else "Inactive"),
        }

    def totals(self, items, filters, user):
        return [Total("Items", items.count(), accent="teal", icon="bi-box-seam")]


@register
class SupplierListReport(Report):
    key = "supplier_list"
    category = "master"
    title = "Supplier list"
    description = "Active suppliers with their contact details."
    icon = "bi-truck"
    accent = "teal"
    permission = "supplier.view"
    noun, noun_plural = "supplier", "suppliers"
    columns = (
        Column("code", "Code"),
        Column("name", "Supplier", "link"),
        Column("contact", "Contact person"),
        Column("phone", "Phone"),
        Column("email", "Email", wide_only=True),
        Column("address", "Address", wide_only=True),
    )

    def queryset(self, filters, user):
        return Supplier.objects.filter(is_active=True).order_by("code")

    def row(self, s):
        return {
            "code": s.code,
            "name": Link(s.name, reverse("suppliers:supplier_detail", args=[s.pk])),
            "contact": s.contact_person,
            "phone": s.phone,
            "email": s.email,
            "address": s.address,
        }

    def totals(self, suppliers, filters, user):
        return [Total("Suppliers", suppliers.count(), accent="teal", icon="bi-truck")]


@register
class BankListReport(Report):
    key = "bank_list"
    category = "master"
    title = "Bank list"
    description = "Active banks and branches with routing and SWIFT codes."
    icon = "bi-bank"
    accent = "teal"
    permission = "master.view"
    noun, noun_plural = "bank branch", "bank branches"
    columns = (
        Column("code", "Code"),
        Column("name", "Bank"),
        Column("branch", "Branch"),
        Column("routing", "Routing no."),
        Column("swift", "SWIFT", wide_only=True),
    )

    def queryset(self, filters, user):
        return Bank.objects.filter(is_active=True).order_by("name", "branch")

    def row(self, b):
        return {"code": b.code, "name": b.name, "branch": b.branch, "routing": b.routing_number, "swift": b.swift_code}

    def totals(self, banks, filters, user):
        return [Total("Bank branches", banks.count(), accent="teal", icon="bi-bank")]


# --- Account reports (week 2): journal, ledger, trial balance ---------------------------------------


class JournalForm(DateRangeForm):
    account = forms.ModelChoiceField(required=False, queryset=Account.objects.all(), empty_label="All accounts")
    voucher_type = forms.ModelChoiceField(
        required=False, queryset=VoucherType.objects.all(), empty_label="All voucher types"
    )
    q = forms.CharField(
        required=False,
        max_length=100,
        label="Search",
        widget=forms.TextInput(attrs={"placeholder": "Number or narration"}),
    )


@register
class JournalReport(Report):
    key = "journal"
    category = "account"
    title = "Journal list"
    description = "Every posted journal line (manual and system vouchers) for a period."
    icon = "bi-journal-text"
    accent = "emerald"
    permission = "accounting.view"
    noun, noun_plural = "journal line", "journal lines"
    form_class = JournalForm
    columns = (
        Column("date", "Date", "date"),
        Column("voucher", "Voucher", "link"),
        Column("account", "Account"),
        Column("narration", "Narration", wide_only=True),
        Column("debit", "Debit (৳)", "money"),
        Column("credit", "Credit (৳)", "money"),
    )

    def default_filters(self):
        return _last_days(30)

    def queryset(self, filters, user):
        lines = VoucherLine.objects.filter(
            voucher__status__in=POSTED_STATUSES,
            voucher__voucher_date__gte=filters["date_from"],
            voucher__voucher_date__lte=filters["date_to"],
        ).select_related("voucher", "account")
        if filters.get("account"):
            lines = lines.filter(account=filters["account"])
        if filters.get("voucher_type"):
            lines = lines.filter(voucher__voucher_type=filters["voucher_type"])
        if q := (filters.get("q") or "").strip():
            lines = lines.filter(Q(voucher__number__icontains=q) | Q(voucher__narration__icontains=q))
        return lines.order_by("voucher__voucher_date", "voucher__id", "id")

    def row(self, line):
        return {
            "date": line.voucher.voucher_date,
            "voucher": Link(line.voucher.number, reverse("accounting:voucher_detail", args=[line.voucher_id])),
            "account": f"{line.account.code} {line.account.name}",
            "narration": line.description or line.voucher.narration,
            "debit": line.debit or None,
            "credit": line.credit or None,
        }

    def totals(self, lines, filters, user):
        sums = lines.aggregate(dr=Sum("debit"), cr=Sum("credit"))
        return [
            Total("Debits", sums["dr"] or Decimal("0"), kind="money", accent="emerald", icon="bi-plus-circle"),
            Total("Credits", sums["cr"] or Decimal("0"), kind="money", accent="amber", icon="bi-dash-circle"),
        ]


class LedgerForm(DateRangeForm):
    account = forms.ModelChoiceField(queryset=Account.objects.all(), empty_label=None)


@register
class LedgerReport(Report):
    key = "ledger"
    category = "account"
    title = "Ledger"
    description = "One account's posted entries with the opening balance and a running balance (normal side positive)."
    icon = "bi-book"
    accent = "emerald"
    permission = "accounting.view"
    noun, noun_plural = "entry", "entries"
    form_class = LedgerForm
    columns = (
        Column("date", "Date", "date"),
        Column("voucher", "Voucher", "link"),
        Column("narration", "Narration"),
        Column("debit", "Debit (৳)", "money"),
        Column("credit", "Credit (৳)", "money"),
        Column("balance", "Balance (৳)", "money"),
    )

    def default_filters(self):
        filters = _last_days(30)
        filters["account"] = gl_account(gl_codes.INVENTORY)
        return filters

    def queryset(self, filters, user):
        acc = filters["account"]
        opening = acc.balance(up_to=filters["date_from"] - timedelta(days=1))
        lines = (
            VoucherLine.objects.filter(
                account=acc,
                voucher__status__in=POSTED_STATUSES,
                voucher__voucher_date__gte=filters["date_from"],
                voucher__voucher_date__lte=filters["date_to"],
            )
            .select_related("voucher")
            .order_by("voucher__voucher_date", "voucher__id", "id")
        )
        debit_nature = acc.group.account_type in DEBIT_NATURE
        running = opening
        rows = [
            {
                "date": filters["date_from"],
                "voucher": None,
                "narration": "Opening balance",
                "debit": None,
                "credit": None,
                "balance": opening,
            }
        ]
        for line in lines:
            running += (line.debit - line.credit) if debit_nature else (line.credit - line.debit)
            rows.append(
                {
                    "date": line.voucher.voucher_date,
                    "voucher": Link(line.voucher.number, reverse("accounting:voucher_detail", args=[line.voucher_id])),
                    "narration": line.description or line.voucher.narration,
                    "debit": line.debit or None,
                    "credit": line.credit or None,
                    "balance": running,
                }
            )
        return rows

    def row(self, r):
        return r

    def totals(self, rows, filters, user):
        return [
            Total("Opening balance", rows[0]["balance"], kind="money", accent="slate", icon="bi-skip-start"),
            Total("Closing balance", rows[-1]["balance"], kind="money", accent="emerald", icon="bi-skip-end"),
        ]


class TrialBalanceForm(ReportFilterForm):
    up_to = forms.DateField(label="As at", widget=DATE_WIDGET)


@register
class TrialBalanceReport(Report):
    key = "trial_balance"
    category = "account"
    title = "Trial balance"
    description = "Debit and credit balance of every account. Total debits always equal total credits."
    icon = "bi-layout-split"
    accent = "emerald"
    permission = "accounting.view"
    noun, noun_plural = "account", "accounts"
    form_class = TrialBalanceForm
    columns = (
        Column("code", "Code"),
        Column("account", "Account"),
        Column("type", "Type"),
        Column("debit", "Debit (৳)", "money"),
        Column("credit", "Credit (৳)", "money"),
    )

    def default_filters(self):
        return {"up_to": timezone.localdate()}

    def queryset(self, filters, user):
        return gl_codes.trial_balance(up_to=filters["up_to"])

    def row(self, r):
        acc = r["account"]
        return {
            "code": acc.code,
            "account": acc.name,
            "type": acc.group.get_account_type_display(),
            "debit": r["debit"] or None,
            "credit": r["credit"] or None,
        }

    def totals(self, rows, filters, user):
        debit = sum((r["debit"] for r in rows), Decimal("0"))
        credit = sum((r["credit"] for r in rows), Decimal("0"))
        balanced = debit == credit
        return [
            Total("Total debits", debit, kind="money", accent="emerald", icon="bi-plus-circle"),
            Total("Total credits", credit, kind="money", accent="amber", icon="bi-dash-circle"),
            Total(
                "Difference — balanced" if balanced else "Difference — NOT balanced",
                debit - credit,
                kind="money",
                accent="slate" if balanced else "red",
                icon="bi-check2-circle",
            ),
        ]


# --- Sales (week 2) ----------------------------------------------------------------------------

SALES_GROUPS = {
    # group -> (code field, name field, column label)
    "item": ("order_line__product__sku", "order_line__product__name", "Item"),
    "customer": ("delivery__sales_order__customer__code", "delivery__sales_order__customer__name", "Customer"),
    "sales_person": (
        "delivery__sales_order__customer__sales_person__employee__employee_id",
        "delivery__sales_order__customer__sales_person__employee__full_name",
        "Sales person",
    ),
    "kind": ("delivery__sales_order__kind", "delivery__sales_order__kind", "Type"),
}


class SalesForm(DateRangeForm):
    group_by = forms.ChoiceField(
        label="Group by",
        choices=[("item", "Item"), ("customer", "Customer"), ("sales_person", "Sales person"), ("kind", "Feed / DOC")],
        initial="item",
    )
    customer = forms.ModelChoiceField(required=False, queryset=Customer.objects.all(), empty_label="All customers")


@register
class SalesReport(Report):
    key = "sales"
    category = "sales"
    title = "Sales report"
    description = "Invoiced sales for a period (by invoice date), grouped by item, customer, sales person or type."
    icon = "bi-bar-chart"
    accent = "pink"
    permission = "report.sales"
    noun, noun_plural = "group", "groups"
    form_class = SalesForm
    columns = (
        Column("code", "Code"),
        Column("name", "Name"),
        Column("invoices", "Invoices", "num"),
        Column("quantity", "Quantity", "num"),
        Column("amount", "Sales value", "money"),
    )

    def default_filters(self):
        today = timezone.localdate()
        return {"date_from": today.replace(day=1) - timedelta(days=60), "date_to": today, "group_by": "item"}

    def _lines(self, filters):
        lines = DeliveryLine.objects.filter(
            delivery__invoice__invoice_date__gte=filters["date_from"],
            delivery__invoice__invoice_date__lte=filters["date_to"],
        )
        if filters.get("customer"):
            lines = lines.filter(delivery__sales_order__customer=filters["customer"])
        return lines

    def queryset(self, filters, user):
        code, name, _ = SALES_GROUPS[filters.get("group_by") or "item"]
        return list(
            self._lines(filters)
            .values(group_code=F(code), group_name=F(name))
            .annotate(
                invoices=Count("delivery__invoice", distinct=True),
                units=Sum("quantity"),
                amount=Sum(_money(F("quantity") * F("order_line__unit_price"))),
            )
            .order_by("-amount", "group_code")
        )

    def row(self, r):
        code, name = r["group_code"], r["group_name"]
        if code in OrderKind.values:
            name = OrderKind(code).label
        return {
            "code": code or "—",
            "name": name or "No sales person",
            "invoices": r["invoices"],
            "quantity": r["units"],
            "amount": r["amount"] or Decimal("0.00"),
        }

    def totals(self, rows, filters, user):
        lines = self._lines(filters)
        invoices = lines.values("delivery__invoice").distinct().count()
        amount = sum((r["amount"] or Decimal("0.00") for r in rows), Decimal("0.00"))
        received = SalesInvoice.objects.filter(
            invoice_date__gte=filters["date_from"], invoice_date__lte=filters["date_to"]
        ).aggregate(r=Sum("received_amount"))["r"] or Decimal("0.00")
        return [
            Total("Invoices", invoices, accent="pink", icon="bi-receipt"),
            Total("Sales value", amount, kind="money", accent="violet", icon="bi-graph-up-arrow"),
            Total("Received", received, kind="money", accent="emerald", icon="bi-cash-coin"),
            Total("Still due", amount - received, kind="money", accent="red", icon="bi-hourglass-split"),
        ]


# --- Week 3: profit & loss and balance sheet --------------------------------------------------------------


def _account_movements(date_from=None, date_to=None, types=None):
    """Posted debit/credit per account in a period: {account: (debit, credit)}."""
    lines = VoucherLine.objects.filter(voucher__status__in=POSTED_STATUSES)
    if date_from:
        lines = lines.filter(voucher__voucher_date__gte=date_from)
    if date_to:
        lines = lines.filter(voucher__voucher_date__lte=date_to)
    if types:
        lines = lines.filter(account__group__account_type__in=types)
    sums = list(lines.values("account").annotate(dr=Sum("debit"), cr=Sum("credit")).order_by("account"))
    accounts = Account.objects.select_related("group").in_bulk([r["account"] for r in sums])
    return {accounts[r["account"]]: (r["dr"] or Decimal("0"), r["cr"] or Decimal("0")) for r in sums}


def _natural(account, dr, cr):
    return dr - cr if account.group.account_type in DEBIT_NATURE else cr - dr


@register
class ProfitLossReport(Report):
    key = "profit_loss"
    category = "account"
    title = "Profit & loss"
    description = "Income and expenses posted in a period, and the profit (or loss) they leave."
    icon = "bi-graph-up-arrow"
    accent = "emerald"
    permission = "accounting.view"
    noun, noun_plural = "account", "accounts"
    form_class = DateRangeForm
    columns = (
        Column("section", "Section"),
        Column("code", "Code"),
        Column("account", "Account"),
        Column("amount", "Amount (৳)", "money"),
    )

    def default_filters(self):
        today = timezone.localdate()
        return {"date_from": today.replace(month=1, day=1), "date_to": today}

    def queryset(self, filters, user):
        moves = _account_movements(filters["date_from"], filters["date_to"], types=["INCOME", "EXPENSE"])
        rows = [{"account": acc, "amount": _natural(acc, dr, cr)} for acc, (dr, cr) in moves.items()]
        rows = [r for r in rows if r["amount"] != 0]
        return sorted(rows, key=lambda r: (r["account"].group.account_type != "INCOME", r["account"].code))

    def row(self, r):
        acc = r["account"]
        return {
            "section": "Income" if acc.group.account_type == "INCOME" else "Expenses",
            "code": acc.code,
            "account": acc.name,
            "amount": r["amount"],
        }

    def totals(self, rows, filters, user):
        income = sum((r["amount"] for r in rows if r["account"].group.account_type == "INCOME"), Decimal("0"))
        expenses = sum((r["amount"] for r in rows if r["account"].group.account_type == "EXPENSE"), Decimal("0"))
        profit = income - expenses
        return [
            Total("Income", income, kind="money", accent="emerald", icon="bi-arrow-down-left-circle"),
            Total("Expenses", expenses, kind="money", accent="amber", icon="bi-arrow-up-right-circle"),
            Total(
                "Net profit" if profit >= 0 else "Net loss",
                profit,
                kind="money",
                accent="violet" if profit >= 0 else "red",
                icon="bi-trophy",
            ),
        ]


@register
class BalanceSheetReport(Report):
    key = "balance_sheet"
    category = "account"
    title = "Balance sheet"
    description = (
        "Assets against liabilities and equity at a date. Profit not yet closed into equity is shown as "
        "its own line, so both sides always agree."
    )
    icon = "bi-bank2"
    accent = "emerald"
    permission = "accounting.view"
    noun, noun_plural = "line", "lines"
    form_class = TrialBalanceForm
    columns = (
        Column("section", "Section"),
        Column("code", "Code"),
        Column("account", "Account"),
        Column("amount", "Balance (৳)", "money"),
    )
    ORDER = {"ASSET": 0, "LIABILITY": 1, "EQUITY": 2}
    LABELS = {"ASSET": "Assets", "LIABILITY": "Liabilities", "EQUITY": "Equity"}

    def default_filters(self):
        return {"up_to": timezone.localdate()}

    def queryset(self, filters, user):
        rows, profit = [], Decimal("0")
        for acc, (dr, cr) in _account_movements(date_to=filters["up_to"]).items():
            kind = acc.group.account_type
            if kind in ("INCOME", "EXPENSE"):
                profit += cr - dr  # income adds, expenses subtract
            elif _natural(acc, dr, cr) != 0:
                rows.append({"section": kind, "code": acc.code, "account": acc.name, "amount": _natural(acc, dr, cr)})
        if profit:
            rows.append({"section": "EQUITY", "code": "—", "account": "Profit / loss not yet closed", "amount": profit})
        return sorted(rows, key=lambda r: (self.ORDER[r["section"]], r["code"]))

    def row(self, r):
        return {**r, "section": self.LABELS[r["section"]]}

    def totals(self, rows, filters, user):
        assets = sum((r["amount"] for r in rows if r["section"] == "ASSET"), Decimal("0"))
        other = sum((r["amount"] for r in rows if r["section"] != "ASSET"), Decimal("0"))
        balanced = assets == other
        return [
            Total("Assets", assets, kind="money", accent="emerald", icon="bi-building"),
            Total("Liabilities + equity", other, kind="money", accent="amber", icon="bi-people"),
            Total(
                "Difference — balanced" if balanced else "Difference — NOT balanced",
                assets - other,
                kind="money",
                accent="slate" if balanced else "red",
                icon="bi-check2-circle",
            ),
        ]


# --- Week 3: distribution and transport --------------------------------------------------------------------


class TripReportForm(DateRangeForm):
    vehicle = forms.ModelChoiceField(required=False, queryset=Vehicle.objects.all(), empty_label="All vehicles")


@register
class DistributionReport(Report):
    key = "distribution"
    category = "distribution"
    title = "Distribution report"
    description = "Trips in a period: route, vehicle and driver, deliveries made and brought back, distance and cost."
    icon = "bi-bar-chart-line"
    accent = "blue"
    permission = "report.distribution"
    noun, noun_plural = "trip", "trips"
    form_class = TripReportForm
    columns = (
        Column("trip", "Trip", "link"),
        Column("date", "Date", "date"),
        Column("route", "Route"),
        Column("vehicle", "Vehicle"),
        Column("driver", "Driver", wide_only=True),
        Column("stops", "Deliveries", "num"),
        Column("delivered", "Delivered", "num"),
        Column("returned", "Brought back", "num"),
        Column("km", "km", "num"),
        Column("cost", "Trip bill", "money"),
        Column("status", "Status", "status"),
    )

    def default_filters(self):
        today = timezone.localdate()
        return {"date_from": today.replace(day=1) - timedelta(days=60), "date_to": today}

    def queryset(self, filters, user):
        trips = (
            Trip.objects.filter(trip_date__gte=filters["date_from"], trip_date__lte=filters["date_to"])
            .exclude(status=TripStatus.CANCELLED)
            .select_related("vehicle", "driver__employee", "bill")
            .annotate(
                stop_count=Count("stops"),
                delivered_count=Count("stops", filter=Q(stops__delivered=True)),
                returned_count=Count("stops", filter=Q(stops__delivered=False)),
            )
        )
        if filters.get("vehicle"):
            trips = trips.filter(vehicle=filters["vehicle"])
        return trips.order_by("-trip_date", "-id")

    def row(self, t):
        bill = getattr(t, "bill", None)
        return {
            "trip": Link(t.number, reverse("distribution:trip_detail", args=[t.pk])),
            "date": t.trip_date,
            "route": t.route,
            "vehicle": str(t.vehicle or "—"),
            "driver": t.driver.employee.full_name if t.driver else "—",
            "stops": t.stop_count,
            "delivered": t.delivered_count,
            "returned": t.returned_count,
            "km": t.distance_km or 0,
            "cost": bill.amount if bill else None,
            "status": Status(t.status, t.get_status_display()),
        }

    def totals(self, trips, filters, user):
        trips = list(trips)
        return [
            Total("Trips", len(trips), accent="blue", icon="bi-geo-alt"),
            Total("Deliveries made", sum(t.delivered_count for t in trips), accent="emerald", icon="bi-check2-all"),
            Total("Brought back", sum(t.returned_count for t in trips), accent="red", icon="bi-arrow-return-left"),
            Total("Distance (km)", sum(t.distance_km or 0 for t in trips), accent="violet", icon="bi-signpost"),
        ]


@register
class TransportCostReport(Report):
    key = "transport_costs"
    category = "transport"
    title = "Transport cost per vehicle"
    description = "Expenses, rent and trip bills per vehicle for a period, with the trips and distance driven."
    icon = "bi-bar-chart-steps"
    accent = "cyan"
    permission = "report.transport"
    noun, noun_plural = "vehicle", "vehicles"
    form_class = DateRangeForm
    columns = (
        Column("vehicle", "Vehicle"),
        Column("type", "Type"),
        Column("ownership", "Ownership", wide_only=True),
        Column("trips", "Trips", "num"),
        Column("km", "km", "num"),
        Column("expenses", "Expenses", "money"),
        Column("rent", "Rent", "money"),
        Column("bills", "Trip bills", "money"),
        Column("total", "Total cost", "money"),
        Column("per_km", "Cost per km", "money"),
    )

    def default_filters(self):
        today = timezone.localdate()
        return {"date_from": today.replace(day=1) - timedelta(days=60), "date_to": today}

    def queryset(self, filters, user):
        start, end = filters["date_from"], filters["date_to"]
        zero = Decimal("0.00")
        rows = []
        for v in Vehicle.objects.select_related("vehicle_type").order_by("registration_no"):
            trips = v.trips.filter(status=TripStatus.COMPLETED, trip_date__gte=start, trip_date__lte=end)
            expenses = v.expenses.filter(expense_date__gte=start, expense_date__lte=end).aggregate(s=Sum("amount"))["s"]
            rent = v.rents.filter(payment_date__gte=start, payment_date__lte=end).aggregate(s=Sum("amount"))["s"]
            bills = TripBill.objects.filter(trip__vehicle=v, bill_date__gte=start, bill_date__lte=end)
            bills = bills.aggregate(s=Sum("amount"))["s"]
            km = trips.aggregate(s=Sum("distance_km"))["s"] or 0
            total = (expenses or zero) + (rent or zero) + (bills or zero)
            if total or km:
                rows.append(
                    {
                        "vehicle": v.registration_no,
                        "type": v.vehicle_type.name,
                        "ownership": v.get_ownership_display(),
                        "trips": trips.count(),
                        "km": km,
                        "expenses": expenses or zero,
                        "rent": rent or zero,
                        "bills": bills or zero,
                        "total": total,
                        "per_km": (total / km).quantize(Decimal("0.01")) if km else None,
                    }
                )
        return sorted(rows, key=lambda r: -r["total"])

    def row(self, r):
        return r

    def totals(self, rows, filters, user):
        def total(key):
            return sum((r[key] for r in rows), Decimal("0.00"))

        return [
            Total("Expenses", total("expenses"), kind="money", accent="amber", icon="bi-fuel-pump"),
            Total("Rent", total("rent"), kind="money", accent="violet", icon="bi-cash-coin"),
            Total("Trip bills", total("bills"), kind="money", accent="blue", icon="bi-receipt-cutoff"),
            Total("Total transport cost", total("total"), kind="money", accent="red", icon="bi-calculator"),
        ]


class PapersForm(ReportFilterForm):
    days = forms.IntegerField(label="Expiring within (days)", min_value=0, max_value=365, initial=30)


@register
class TransportPapersReport(Report):
    key = "transport_papers"
    category = "transport"
    title = "Papers and licences expiring"
    description = "Vehicle papers and driving licences that are expired or expire within the chosen number of days."
    icon = "bi-exclamation-triangle"
    accent = "cyan"
    permission = "transport.view"
    noun, noun_plural = "paper", "papers"
    form_class = PapersForm
    columns = (
        Column("what", "Vehicle / person"),
        Column("paper", "Paper"),
        Column("expiry", "Valid until", "date"),
        Column("days", "Days left", "num"),
        Column("state", "State", "status"),
    )

    def default_filters(self):
        return {"days": 30}

    def queryset(self, filters, user):
        today = timezone.localdate()
        limit = today + timedelta(days=filters.get("days") or 0)
        rows = []
        for v in Vehicle.objects.filter(is_active=True).order_by("registration_no"):
            for field, label in VEHICLE_DOCUMENTS:
                day = getattr(v, field)
                if day <= limit:
                    rows.append({"what": v.registration_no, "paper": label, "expiry": day, "days": (day - today).days})
        crew = TransportEmployee.objects.filter(is_active=True, licence_expiry__lte=limit).select_related("employee")
        for c in crew:
            rows.append(
                {
                    "what": c.employee.full_name,
                    "paper": "Driving licence",
                    "expiry": c.licence_expiry,
                    "days": (c.licence_expiry - today).days,
                }
            )
        return sorted(rows, key=lambda r: r["expiry"])

    def row(self, r):
        expired = r["days"] < 0
        return {**r, "state": Status("CRITICAL" if expired else "PENDING", "Expired" if expired else "Expiring")}

    def totals(self, rows, filters, user):
        expired = sum(1 for r in rows if r["days"] < 0)
        return [
            Total("Expired", expired, accent="red", icon="bi-x-octagon"),
            Total("Expiring soon", len(rows) - expired, accent="amber", icon="bi-hourglass-split"),
        ]
