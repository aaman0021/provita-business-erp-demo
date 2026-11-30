"""Simple-master framework (docs/Project_Structure_Plan.md §2): one definition gives a complete,
consistent master-data screen — list with search and status filter, colour-headed table, create/edit
form, activate/deactivate (never delete), activity-log entries and server-side permission checks.

    @register
    class BankMaster(Master):
        key = "bank"; model = Bank; title = "Banks"; ...
        fields = ("code", "name", "branch")
        columns = (Col("code", "Code"), Col("name", "Name"))

    urlpatterns = master_urls(BankMaster)   # bank_list, bank_create, bank_update, bank_set_active

Business rules stay in the model's clean() (validation) and in `deactivation_blockers()` (what stops a
record from being deactivated). Shell level: it uses accounts.permissions; business apps import it.
"""

from dataclasses import dataclass

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity

from .exceptions import BusinessRuleError
from .forms import BootstrapFormMixin
from .pagination import paginate
from .services import apply_changes, set_active_with_log


@dataclass(frozen=True)
class Col:
    """A list column. `attr` may follow relations with dots ("group.name"); kind: text | num | active | code."""

    attr: str
    label: str
    kind: str = "text"
    wide_only: bool = False


class CodeInCapitalsMixin:
    """Codes are stored in capitals; accept them typed in any case (before the capitals-only check runs)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        key = self.add_prefix("code")
        if self.is_bound and "code" in self.fields and key in self.data:
            data = self.data.copy()
            data[key] = (data.get(key) or "").strip().upper()
            self.data = data


class Master:
    key = ""  # url names: <key>_list, <key>_create, <key>_update, <key>_set_active
    model = None
    title = ""
    noun, noun_plural = "record", "records"
    description = ""
    icon = "bi-collection"
    accent = "teal"
    module_key = "masters"  # breadcrumb: the module page this master belongs to
    module_name = "Master"
    view_permission = ""
    manage_permission = ""
    fields: tuple[str, ...] = ()
    widgets: dict = {}
    columns: tuple[Col, ...] = ()
    search_fields: tuple[str, ...] = ()
    ordering: tuple[str, ...] = ("name",)
    select_related: tuple[str, ...] = ()

    # --- Hooks ------------------------------------------------------------------------------------
    def deactivation_blockers(self, obj) -> list[str]:
        """Reasons why `obj` cannot be deactivated (empty list = allowed)."""
        return []

    def form_class(self):
        form = modelform_factory(self.model, fields=self.fields, widgets=self.widgets)
        return type(f"{self.model.__name__}MasterForm", (CodeInCapitalsMixin, BootstrapFormMixin, form), {})

    def queryset(self):
        return self.model.objects.select_related(*self.select_related).order_by(*self.ordering)

    def url(self, action: str, *args) -> str:
        return reverse(f"{self.namespace}:{self.key}_{action}", args=args)

    @property
    def url_list(self) -> str:
        return self.url("list")

    @property
    def url_create(self) -> str:
        return self.url("create")

    namespace = ""  # set by master_urls()


MASTERS: dict[str, Master] = {}


def register(cls):
    MASTERS[cls.key] = cls()
    return cls


def _value(obj, attr: str):
    for part in attr.split("."):
        obj = getattr(obj, part, None) if obj is not None else None
        if callable(obj):
            obj = obj()
    return obj


# --- Views --------------------------------------------------------------------------------------


class StatusFilter(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False, choices=[("active", "Active"), ("inactive", "Inactive"), ("all", "All")], initial="active"
    )


def _list(request, master: Master):
    ensure_can(request.user, master.view_permission)
    form = StatusFilter(request.GET or None)
    records = master.queryset()
    status, q = "active", ""
    if form.is_valid():
        status = form.cleaned_data["status"] or "active"
        q = form.cleaned_data["q"].strip()
    if status == "active":
        records = records.filter(is_active=True)
    elif status == "inactive":
        records = records.filter(is_active=False)
    if q and master.search_fields:
        condition = Q()
        for name in master.search_fields:
            condition |= Q(**{f"{name}__icontains": q})
        records = records.filter(condition)
    page = paginate(request, records)
    rows = [(obj, [(col, _value(obj, col.attr)) for col in master.columns]) for obj in page]
    return render(
        request,
        "core/master_list.html",
        {
            "master": master,
            "page": page,
            "rows": rows,
            "q": q,
            "status": status,
            "can_manage": can(request.user, master.manage_permission),
        },
    )


@transaction.atomic
def _save(request, master: Master, obj=None):
    ensure_can(request.user, master.manage_permission)
    form_class = master.form_class()
    if obj is not None:
        obj = master.model.objects.select_for_update().get(pk=obj.pk)
    form = form_class(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        try:
            if obj is None:
                record = form.save()
                log_activity(actor=request.user, action=Action.CREATE, entity=record, request=request)
            else:
                original = master.model.objects.get(pk=obj.pk)
                changes = apply_changes(original, form.cleaned_data, master.fields)
                record = form.save()
                if changes:
                    log_activity(
                        actor=request.user, action=Action.UPDATE, entity=record, changes=changes, request=request
                    )
        except BusinessRuleError as exc:
            transaction.set_rollback(True)
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{master.noun.capitalize()} '{record}' saved.")
            return redirect(master.url("list"))
    return render(request, "core/master_form.html", {"master": master, "form": form, "obj": obj})


@transaction.atomic
def _set_active(request, master: Master, pk):
    ensure_can(request.user, master.manage_permission)
    obj = get_object_or_404(master.model.objects.select_for_update(), pk=pk)
    active = request.POST.get("active") == "1"
    blockers = [] if active else master.deactivation_blockers(obj)
    if blockers:
        messages.error(request, " ".join(blockers))
    else:
        set_active_with_log(actor=request.user, instance=obj, active=active, request=request)
        messages.success(request, f"{master.noun.capitalize()} '{obj}' {'reactivated' if active else 'deactivated'}.")
    return redirect(master.url("list"))


def master_urls(*classes, namespace: str) -> list:
    """URL patterns for the given registered masters, inside the app's namespace."""
    patterns = []
    for cls in classes:
        master = MASTERS[cls.key]
        master.namespace = namespace
        slug = master.key.replace("_", "-")

        def bind(view, m=master):
            def wrapped(request, *args, **kwargs):
                return view(request, m, *args, **kwargs)

            return login_required(wrapped)

        patterns += [
            path(f"{slug}/", bind(_list), name=f"{master.key}_list"),
            path(f"{slug}/new/", bind(_save), name=f"{master.key}_create"),
            path(
                f"{slug}/<int:pk>/edit/",
                bind(lambda request, m, pk: _save(request, m, get_object_or_404(m.model, pk=pk))),
                name=f"{master.key}_update",
            ),
            path(f"{slug}/<int:pk>/status/", require_POST(bind(_set_active)), name=f"{master.key}_set_active"),
        ]
    return patterns
