"""Business logic for suppliers."""

import re

from django.db import transaction

from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError
from apps.core.registry import deactivation_blockers
from apps.core.services import apply_changes, set_active_with_log

from .models import Supplier

SUPPLIER_FIELDS = ("code", "name", "contact_person", "email", "phone", "address", "notes")
CODE_PREFIX = "SUP-"


def suggest_next_supplier_code() -> str:
    """Suggest the next code such as SUP-007."""
    pattern = re.compile(rf"^{re.escape(CODE_PREFIX)}(\d+)$")
    highest = 0
    for code in Supplier.objects.filter(code__startswith=CODE_PREFIX).values_list("code", flat=True):
        match = pattern.match(code)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{CODE_PREFIX}{highest + 1:03d}"


@transaction.atomic
def create_supplier(*, actor, data: dict, request=None) -> Supplier:
    ensure_can(actor, "supplier.manage")
    supplier = Supplier(created_by=actor, **{f: data[f] for f in SUPPLIER_FIELDS if f in data})
    supplier.code = (supplier.code or "").strip().upper()
    supplier.full_clean()
    supplier.save()
    log_activity(actor=actor, action=Action.CREATE, entity=supplier, request=request)
    return supplier


@transaction.atomic
def update_supplier(*, actor, supplier: Supplier, data: dict, request=None) -> Supplier:
    ensure_can(actor, "supplier.manage")
    supplier = Supplier.objects.select_for_update().get(pk=supplier.pk)
    changes = apply_changes(supplier, data, SUPPLIER_FIELDS)
    supplier.full_clean()
    supplier.save()
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=supplier, changes=changes, request=request)
    return supplier


@transaction.atomic
def set_supplier_active(*, actor, supplier: Supplier, active: bool, request=None) -> Supplier:
    """Deactivate/reactivate. Deactivation is blocked while the supplier has open POs (BR-09)."""
    ensure_can(actor, "supplier.deactivate")
    supplier = Supplier.objects.select_for_update().get(pk=supplier.pk)
    if not active:
        blockers = deactivation_blockers(supplier)  # e.g. open purchase orders (BR-09)
        if blockers:
            raise BusinessRuleError(" ".join(blockers))
    return set_active_with_log(actor=actor, instance=supplier, active=active, request=request)
