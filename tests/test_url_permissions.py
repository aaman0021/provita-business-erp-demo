"""Data-driven permission-matrix test (doc 03 §4, SEC-01).

Every project URL must appear in PERMISSION_CASES. A URL that is added without a row here makes
`test_every_url_is_covered` fail, so no page can ship without an access-control test.
"""

import itertools

import pytest
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.accounts.models import Role

LOGIN = "login"  # expected outcome: redirected to the login page
OK, FORBIDDEN, NOT_ALLOWED, REDIRECT = 200, 403, 405, 302
ADMIN, MANAGER, STAFF = Role.ADMIN, Role.MANAGER, Role.STAFF
HR, EMP = Role.HR_OFFICER, Role.EMPLOYEE  # added in Phase 2

NOT_FOUND = 404
# REST API (Phase 3): JSON status codes instead of redirects.
UNAUTH, BAD_REQUEST, CREATED, NO_CONTENT = 401, 400, 201, 204
EVERYONE_OK = {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: OK}

MANAGERS_ONLY = {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: FORBIDDEN}
MANAGERS_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: REDIRECT, STAFF: FORBIDDEN}
POST_ONLY = {ADMIN: NOT_ALLOWED, MANAGER: NOT_ALLOWED, STAFF: NOT_ALLOWED}

# Object arguments: the test builds a fresh object of this kind and uses its pk.
PRODUCT, CATEGORY, SUPPLIER = ("obj", "product"), ("obj", "category"), ("obj", "supplier")
PO_DRAFT, PO_SUBMITTED, PO_APPROVED, GRN = (
    ("obj", "po_draft"),
    ("obj", "po_submitted"),
    ("obj", "po_approved"),
    (
        "obj",
        "grn",
    ),
)
SR_DRAFT, SR_SUBMITTED, SR_APPROVED = ("obj", "sr_draft"), ("obj", "sr_submitted"), ("obj", "sr_approved")
SI = ("obj", "si")
RECORD, DEPARTMENT, DESIGNATION = ("obj", "employee_record"), ("obj", "department"), ("obj", "designation")
OBJECT_FIXTURES = {"product": "make_product", "category": "make_category", "supplier": "make_supplier"}

# HR screens: Administrators and HR Officers only.
HR_ONLY = {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN, HR: OK, EMP: FORBIDDEN}
HR_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: FORBIDDEN, STAFF: FORBIDDEN, HR: REDIRECT, EMP: FORBIDDEN}
EVERY_ROLE_OK = {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: OK, HR: OK, EMP: OK}


def _build_object(request, kind):
    """Build a fresh object for a URL argument. POs are created by a separate staff member, so the
    role being tested is never the creator (ownership rules are tested in apps/purchasing/tests)."""
    if kind in OBJECT_FIXTURES:
        return request.getfixturevalue(OBJECT_FIXTURES[kind])()
    if kind in ("employee_record", "department", "designation"):
        return _build_hr_object(request, kind)
    if kind in WEEK1_BUILDERS:
        return WEEK1_BUILDERS[kind](request)
    if kind == "movement":
        from apps.inventory.models import Reason
        from apps.inventory.services import adjust_stock

        actor = request.getfixturevalue("make_employee")(role=ADMIN)
        product = request.getfixturevalue("make_product")()
        return adjust_stock(actor=actor, product=product, direction="IN", quantity=5, reason=Reason.OPENING_BALANCE)
    from django.utils import timezone

    from apps.purchasing import services as po

    make_employee = request.getfixturevalue("make_employee")
    creator, approver = make_employee(role=STAFF), make_employee(role=ADMIN)
    if kind.startswith("sr_") or kind == "si":
        return _build_requisition(request, kind, creator, approver)
    order = po.create_po(
        actor=creator,
        supplier=request.getfixturevalue("make_supplier")(),
        order_date=timezone.localdate(),
        lines=[{"product": request.getfixturevalue("make_product")(), "quantity": 5}],
    )
    if kind == "po_draft":
        return order
    po.submit_po(actor=creator, po=order)
    if kind == "po_submitted":
        return order
    po.approve_po(actor=approver, po=order)
    if kind == "po_approved":
        return order
    return po.receive_goods(
        actor=creator, po=order, quantities={order.lines.get().pk: 1}, received_date=timezone.localdate()
    )


def _build_hr_object(request, kind):
    from apps.accounts.models import Department, Designation

    n = next(_hr_counter)
    if kind == "employee_record":
        return request.getfixturevalue("make_employee")(role=STAFF).employee_record
    if kind == "department":
        return Department.objects.create(code=f"TD{n}", name=f"Test department {n}")
    return Designation.objects.create(title=f"Test designation {n}")


_hr_counter = itertools.count(1)


def _build_requisition(request, kind, creator, approver):
    from django.utils import timezone

    from apps.inventory.models import Reason
    from apps.inventory.services import adjust_stock
    from apps.requisitions import services as sr

    product = request.getfixturevalue("make_product")()
    adjust_stock(actor=approver, product=product, direction="IN", quantity=50, reason=Reason.OPENING_BALANCE)
    req = sr.create_requisition(
        actor=creator, department="Production", purpose="Test", lines=[{"product": product, "quantity": 5}]
    )
    if kind == "sr_draft":
        return req
    sr.submit_requisition(actor=creator, sr=req)
    if kind == "sr_submitted":
        return req
    sr.approve_requisition(actor=approver, sr=req)
    if kind == "sr_approved":
        return req
    return sr.issue_against_requisition(
        actor=approver, sr=req, quantities={req.lines.get().pk: 1}, issued_date=timezone.localdate()
    )


ALL_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: REDIRECT, STAFF: REDIRECT}
OWNER_ONLY_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: REDIRECT, STAFF: FORBIDDEN}

# (url name, URL argument, method, {who: expected})
# URL argument: False = none, True = a target employee's pk, a string = that literal value (module key),
# or one of PRODUCT / CATEGORY / SUPPLIER.
# `who` is "anon" or a role. POSTs send an empty form, so "OK" means the form came back with errors.
PERMISSION_CASES = [
    ("core:dashboard", False, "get", EVERYONE_OK),
    ("core:module", "administration", "get", {**EVERY_ROLE_OK, EMP: FORBIDDEN}),
    ("core:module", "masters", "get", EVERYONE_OK),
    ("core:module", "inventory", "get", EVERYONE_OK),
    ("core:module", "procurement", "get", EVERYONE_OK),
    ("core:module", "reports", "get", EVERYONE_OK),  # built in Phase 3
    # The owner's 10-module structure (2026-11-15): planned modules open for the roles that will use them.
    ("core:module", "accounting", "get", MANAGERS_ONLY),
    ("core:module", "sales", "get", EVERYONE_OK),  # week 2: store staff take orders and dispatch
    ("core:module", "distribution", "get", EVERYONE_OK),
    ("core:module", "transportation", "get", EVERYONE_OK),
    ("core:module", "support", "get", EVERY_ROLE_OK),
    ("core:module", "no-such-module", "get", {ADMIN: NOT_FOUND, STAFF: NOT_FOUND}),
    ("accounts:login", False, "get", {"anon": OK, ADMIN: REDIRECT, MANAGER: REDIRECT, STAFF: REDIRECT}),
    ("accounts:logout", False, "post", {"anon": REDIRECT, ADMIN: REDIRECT, MANAGER: REDIRECT, STAFF: REDIRECT}),
    ("accounts:password_change", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: OK}),
    ("accounts:profile", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: OK}),
    ("accounts:employee_list", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_create", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_create", False, "post", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_detail", True, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_update", True, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_update", True, "post", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:employee_set_active", True, "get", {ADMIN: NOT_ALLOWED, MANAGER: NOT_ALLOWED, STAFF: NOT_ALLOWED}),
    (
        "accounts:employee_set_active",
        True,
        "post",
        {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: FORBIDDEN, STAFF: FORBIDDEN},
    ),
    ("accounts:employee_reset_password", True, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    (
        "accounts:employee_reset_password",
        True,
        "post",
        # Empty form = reset to the default password, then redirect to the employee page.
        {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: FORBIDDEN, STAFF: FORBIDDEN},
    ),
    # --- Administration: HR records (Phase 2) ---
    ("accounts:directory", False, "get", EVERY_ROLE_OK),
    ("accounts:hr_employee_list", False, "get", HR_ONLY),
    ("accounts:hr_employee_create", False, "get", HR_ONLY),
    ("accounts:hr_employee_create", False, "post", HR_ONLY),
    ("accounts:hr_employee_detail", RECORD, "get", HR_ONLY),
    ("accounts:hr_employee_update", RECORD, "get", HR_ONLY),
    ("accounts:hr_employee_update", RECORD, "post", HR_ONLY),
    ("accounts:hr_employee_status", RECORD, "get", POST_ONLY),
    # An empty status form is refused with a message and a redirect back to the employee.
    ("accounts:hr_employee_status", RECORD, "post", HR_REDIRECT),
    ("accounts:department_list", False, "get", HR_ONLY),
    ("accounts:department_create", False, "get", HR_ONLY),
    ("accounts:department_create", False, "post", HR_ONLY),
    ("accounts:department_update", DEPARTMENT, "get", HR_ONLY),
    ("accounts:department_update", DEPARTMENT, "post", HR_ONLY),
    ("accounts:department_set_active", DEPARTMENT, "get", POST_ONLY),
    ("accounts:department_set_active", DEPARTMENT, "post", HR_REDIRECT),
    ("accounts:designation_list", False, "get", HR_ONLY),
    ("accounts:designation_create", False, "get", HR_ONLY),
    ("accounts:designation_create", False, "post", HR_ONLY),
    ("accounts:designation_update", DESIGNATION, "get", HR_ONLY),
    ("accounts:designation_update", DESIGNATION, "post", HR_ONLY),
    ("accounts:designation_set_active", DESIGNATION, "get", POST_ONLY),
    ("accounts:designation_set_active", DESIGNATION, "post", HR_REDIRECT),
    ("accounts:role_list", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    ("accounts:permission_list", False, "get", {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}),
    # --- Masters: categories ---
    ("catalog:category_list", False, "get", EVERYONE_OK),
    ("catalog:category_create", False, "get", MANAGERS_ONLY),
    ("catalog:category_create", False, "post", MANAGERS_ONLY),
    ("catalog:category_update", CATEGORY, "get", MANAGERS_ONLY),
    ("catalog:category_update", CATEGORY, "post", MANAGERS_ONLY),
    ("catalog:category_set_active", CATEGORY, "get", POST_ONLY),
    ("catalog:category_set_active", CATEGORY, "post", MANAGERS_REDIRECT),
    # --- Masters: products ---
    ("catalog:product_list", False, "get", EVERYONE_OK),
    ("catalog:product_create", False, "get", MANAGERS_ONLY),
    ("catalog:product_create", False, "post", MANAGERS_ONLY),
    ("catalog:product_detail", PRODUCT, "get", EVERYONE_OK),
    ("catalog:product_update", PRODUCT, "get", MANAGERS_ONLY),
    ("catalog:product_update", PRODUCT, "post", MANAGERS_ONLY),
    ("catalog:product_set_active", PRODUCT, "get", POST_ONLY),
    ("catalog:product_set_active", PRODUCT, "post", MANAGERS_REDIRECT),
    # --- Masters: suppliers ---
    ("suppliers:supplier_list", False, "get", EVERYONE_OK),
    ("suppliers:supplier_create", False, "get", MANAGERS_ONLY),
    ("suppliers:supplier_create", False, "post", MANAGERS_ONLY),
    ("suppliers:supplier_detail", SUPPLIER, "get", EVERYONE_OK),
    ("suppliers:supplier_update", SUPPLIER, "get", MANAGERS_ONLY),
    ("suppliers:supplier_update", SUPPLIER, "post", MANAGERS_ONLY),
    ("suppliers:supplier_set_active", SUPPLIER, "get", POST_ONLY),
    ("suppliers:supplier_set_active", SUPPLIER, "post", MANAGERS_REDIRECT),
    # --- Inventory (all roles; empty POST forms come back with errors) ---
    ("inventory:stock_levels", False, "get", EVERYONE_OK),
    ("inventory:stock_issue", False, "get", EVERYONE_OK),
    ("inventory:stock_issue", False, "post", EVERYONE_OK),
    ("inventory:stock_adjust", False, "get", EVERYONE_OK),
    ("inventory:stock_adjust", False, "post", EVERYONE_OK),
    ("inventory:stock_ledger", False, "get", EVERYONE_OK),
    # --- Procurement (POs created by another staff member; see _build_object) ---
    ("purchasing:po_list", False, "get", EVERYONE_OK),
    ("purchasing:po_approvals", False, "get", MANAGERS_ONLY),
    ("purchasing:po_create", False, "get", EVERYONE_OK),
    ("purchasing:po_create", False, "post", EVERYONE_OK),
    ("purchasing:po_detail", PO_DRAFT, "get", EVERYONE_OK),
    # Staff may only edit/submit/delete their OWN drafts -> 403 on someone else's.
    ("purchasing:po_update", PO_DRAFT, "get", MANAGERS_ONLY),
    ("purchasing:po_update", PO_DRAFT, "post", MANAGERS_ONLY),
    ("purchasing:po_submit", PO_DRAFT, "get", POST_ONLY),
    ("purchasing:po_submit", PO_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("purchasing:po_delete", PO_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("purchasing:po_approve", PO_SUBMITTED, "get", POST_ONLY),
    ("purchasing:po_approve", PO_SUBMITTED, "post", MANAGERS_REDIRECT),
    ("purchasing:po_reject", PO_SUBMITTED, "post", MANAGERS_REDIRECT),
    ("purchasing:po_revise", PO_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("purchasing:po_cancel", PO_SUBMITTED, "post", MANAGERS_REDIRECT),
    ("purchasing:po_close", PO_APPROVED, "post", MANAGERS_REDIRECT),
    ("purchasing:grn_create", PO_APPROVED, "get", EVERYONE_OK),
    ("purchasing:grn_create", PO_APPROVED, "post", EVERYONE_OK),
    ("purchasing:grn_list", False, "get", EVERYONE_OK),
    ("purchasing:grn_detail", GRN, "get", EVERYONE_OK),
    # --- Store requisitions (requested by another staff member; see _build_requisition) ---
    ("requisitions:sr_list", False, "get", EVERYONE_OK),
    ("requisitions:sr_approvals", False, "get", MANAGERS_ONLY),
    ("requisitions:sr_to_issue", False, "get", EVERYONE_OK),
    ("requisitions:sr_create", False, "get", EVERYONE_OK),
    ("requisitions:sr_create", False, "post", EVERYONE_OK),
    ("requisitions:sr_detail", SR_DRAFT, "get", EVERYONE_OK),
    ("requisitions:sr_update", SR_DRAFT, "get", MANAGERS_ONLY),
    ("requisitions:sr_update", SR_DRAFT, "post", MANAGERS_ONLY),
    ("requisitions:sr_submit", SR_DRAFT, "get", POST_ONLY),
    ("requisitions:sr_submit", SR_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("requisitions:sr_delete", SR_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("requisitions:sr_approve", SR_SUBMITTED, "get", POST_ONLY),
    ("requisitions:sr_approve", SR_SUBMITTED, "post", MANAGERS_REDIRECT),
    ("requisitions:sr_reject", SR_SUBMITTED, "post", MANAGERS_REDIRECT),
    ("requisitions:sr_revise", SR_DRAFT, "post", OWNER_ONLY_REDIRECT),
    ("requisitions:sr_cancel", SR_SUBMITTED, "post", OWNER_ONLY_REDIRECT),
    ("requisitions:sr_close", SR_APPROVED, "post", MANAGERS_REDIRECT),
    ("requisitions:issue_create", SR_APPROVED, "get", EVERYONE_OK),
    ("requisitions:issue_create", SR_APPROVED, "post", EVERYONE_OK),
    ("requisitions:issue_list", False, "get", EVERYONE_OK),
    ("requisitions:issue_detail", SI, "get", EVERYONE_OK),
]


# --- Reports (Phase 3): screen and CSV export -------------------------------------------------
REPORT_CASES = []
for _name, _who in [
    ("low_stock", EVERYONE_OK),
    ("movements", EVERYONE_OK),
    ("valuation", MANAGERS_ONLY),
    ("purchases", MANAGERS_ONLY),
    ("activity", MANAGERS_ONLY),  # audit.view_business; security entries are filtered for managers
]:
    REPORT_CASES += [(f"reports:{_name}", False, "get", _who), (f"reports:{_name}_export", False, "get", _who)]
REPORT_CASES.append(("reports:inventory_reports", False, "get", EVERYONE_OK))

# --- REST API (Phase 3): same roles as the web; no session/token -> 401; empty JSON body -> 400 -----
API_READ = {"anon": UNAUTH, ADMIN: OK, MANAGER: OK, STAFF: OK}
API_WRITE_ALL = {"anon": UNAUTH, ADMIN: BAD_REQUEST, MANAGER: BAD_REQUEST, STAFF: BAD_REQUEST}
API_WRITE_MANAGERS = {"anon": UNAUTH, ADMIN: BAD_REQUEST, MANAGER: BAD_REQUEST, STAFF: FORBIDDEN}
API_CASES = [
    ("api:token", False, "post", {"anon": BAD_REQUEST, ADMIN: BAD_REQUEST, MANAGER: BAD_REQUEST, STAFF: BAD_REQUEST}),
    ("api:logout", False, "delete", {"anon": UNAUTH, ADMIN: NO_CONTENT, MANAGER: NO_CONTENT, STAFF: NO_CONTENT}),
    ("api:me", False, "get", API_READ),
    ("api:product-list", False, "get", API_READ),
    ("api:product-detail", PRODUCT, "get", API_READ),
    ("api:product-list", False, "post", {"anon": UNAUTH, ADMIN: NOT_ALLOWED, MANAGER: NOT_ALLOWED, STAFF: NOT_ALLOWED}),
    ("api:supplier-list", False, "get", API_READ),
    ("api:supplier-detail", SUPPLIER, "get", API_READ),
    ("api:movement-list", False, "get", API_READ),
    ("api:movement-detail", ("obj", "movement"), "get", API_READ),
    ("api:movement-issue", False, "post", API_WRITE_ALL),
    ("api:movement-adjust", False, "post", API_WRITE_ALL),
    ("api:po-list", False, "get", API_READ),
    ("api:po-list", False, "post", API_WRITE_ALL),
    ("api:po-detail", PO_DRAFT, "get", API_READ),
    # Someone else's draft: Managers/Admins may submit it, Staff only their own (object rule in the service).
    ("api:po-submit", PO_DRAFT, "post", {"anon": UNAUTH, ADMIN: OK, MANAGER: OK, STAFF: FORBIDDEN}),
    ("api:po-approve", PO_SUBMITTED, "post", {"anon": UNAUTH, ADMIN: OK, MANAGER: OK, STAFF: FORBIDDEN}),
    ("api:po-reject", PO_SUBMITTED, "post", API_WRITE_MANAGERS),  # reason missing -> 400
    ("api:po-cancel", PO_SUBMITTED, "post", API_WRITE_MANAGERS),
    ("api:po-close", PO_APPROVED, "post", API_WRITE_MANAGERS),
    ("api:po-receive", PO_APPROVED, "post", API_WRITE_ALL),
]
PERMISSION_CASES += REPORT_CASES + API_CASES


# --- Week 1 of the structure plan: master screens, warehouses, approval policies, stock documents ----


def _week1_counter():
    return next(_hr_counter)


def _build_item_group(request):
    from apps.catalog.models import ItemGroup

    n = _week1_counter()
    return ItemGroup.objects.create(code=f"IG{n}", name=f"Group {n}")


def _build_bank(request):
    from apps.masterdata.models import Bank

    n = _week1_counter()
    return Bank.objects.create(code=f"BK{n}", name=f"Bank {n}", branch="Main")


def _build_terms(request):
    from apps.masterdata.models import TermsAndConditions

    return TermsAndConditions.objects.create(title=f"Terms {_week1_counter()}", body="Payment within 30 days.")


def _build_sales_person(request):
    from apps.masterdata.models import SalesPerson

    employee = request.getfixturevalue("make_employee")(role=STAFF).employee_record
    return SalesPerson.objects.create(employee=employee, territory="Bogura")


def _build_warehouse(request):
    from apps.inventory.models import Warehouse

    n = _week1_counter()
    return Warehouse.objects.create(code=f"WT{n}", name=f"Test store {n}")


def _build_policy(request):
    from apps.accounts.models import ApprovalDocument, ApprovalPolicy

    ApprovalPolicy.objects.filter(document_type=ApprovalDocument.STOCK_TRANSFER).delete()
    return ApprovalPolicy.objects.create(document_type=ApprovalDocument.STOCK_TRANSFER, requires_approval=False)


def _stocked(request, quantity=20):
    from apps.inventory.models import Reason
    from apps.inventory.services import adjust_stock

    admin = request.getfixturevalue("make_employee")(role=ADMIN)
    product = request.getfixturevalue("make_product")()
    adjust_stock(actor=admin, product=product, direction="IN", quantity=quantity, reason=Reason.OPENING_BALANCE)
    return product


def _build_pending_transfer(request):
    """A transfer waiting for approval, raised by a staff member (so no tested role is its creator)."""
    from apps.accounts.models import ApprovalDocument, ApprovalPolicy
    from apps.inventory.services import create_transfer, default_warehouse

    ApprovalPolicy.objects.update_or_create(
        document_type=ApprovalDocument.STOCK_TRANSFER, defaults={"requires_approval": True, "approver_role": MANAGER}
    )
    product = _stocked(request)
    creator = request.getfixturevalue("make_employee")(role=STAFF)
    return create_transfer(
        actor=creator,
        kind="TRANSFER",
        from_warehouse=default_warehouse(),
        to_warehouse=_build_warehouse(request),
        lines=[{"product": product, "quantity": 5}],
    )


def _build_pending_damage(request):
    from apps.inventory.services import default_warehouse, report_damage

    product = _stocked(request)
    creator = request.getfixturevalue("make_employee")(role=STAFF)
    return report_damage(  # the default policy: a Manager approves
        actor=creator, warehouse=default_warehouse(), product=product, quantity=2, reason="DAMAGED", note="Torn bags"
    )


WEEK1_BUILDERS = {
    "item_group": _build_item_group,
    "bank": _build_bank,
    "terms": _build_terms,
    "sales_person": _build_sales_person,
    "warehouse": _build_warehouse,
    "approval_policy": _build_policy,
    "pending_transfer": _build_pending_transfer,
    "pending_damage": _build_pending_damage,
}

ADMIN_ONLY_OK = {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}
ADMIN_ONLY_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: FORBIDDEN, STAFF: FORBIDDEN}


def _master_cases(namespace, key, view, manage, manage_redirect):
    obj = ("obj", key)
    return [
        (f"{namespace}:{key}_list", False, "get", view),
        (f"{namespace}:{key}_create", False, "get", manage),
        (f"{namespace}:{key}_create", False, "post", manage),  # empty form comes back with errors
        (f"{namespace}:{key}_update", obj, "get", manage),
        (f"{namespace}:{key}_update", obj, "post", manage),
        (f"{namespace}:{key}_set_active", obj, "get", POST_ONLY),
        (f"{namespace}:{key}_set_active", obj, "post", manage_redirect),
    ]


WEEK1_CASES = [
    *_master_cases("catalog", "item_group", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("masterdata", "bank", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("masterdata", "terms", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("masterdata", "sales_person", MANAGERS_ONLY, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("inventory", "warehouse", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("masterdata", "approval_policy", ADMIN_ONLY_OK, ADMIN_ONLY_OK, ADMIN_ONLY_REDIRECT),
    # Stock documents: everyone in the store may view and raise them; approval follows the policy role.
    ("inventory:transfer_list", False, "get", EVERYONE_OK),
    ("inventory:transfer_create", False, "get", EVERYONE_OK),
    ("inventory:transfer_create", False, "post", EVERYONE_OK),
    ("inventory:transfer_detail", ("obj", "pending_transfer"), "get", EVERYONE_OK),
    ("inventory:transfer_approve", ("obj", "pending_transfer"), "get", POST_ONLY),
    ("inventory:transfer_approve", ("obj", "pending_transfer"), "post", MANAGERS_REDIRECT),
    ("inventory:transfer_reject", ("obj", "pending_transfer"), "post", MANAGERS_REDIRECT),  # no reason: message
    ("inventory:putaway_list", False, "get", EVERYONE_OK),
    ("inventory:putaway_create", False, "get", EVERYONE_OK),
    ("inventory:putaway_create", False, "post", EVERYONE_OK),
    ("inventory:damage_list", False, "get", EVERYONE_OK),
    ("inventory:damage_create", False, "get", EVERYONE_OK),
    ("inventory:damage_create", False, "post", EVERYONE_OK),
    ("inventory:damage_detail", ("obj", "pending_damage"), "get", EVERYONE_OK),
    ("inventory:damage_approve", ("obj", "pending_damage"), "get", POST_ONLY),
    ("inventory:damage_approve", ("obj", "pending_damage"), "post", MANAGERS_REDIRECT),
    ("inventory:damage_reject", ("obj", "pending_damage"), "post", MANAGERS_REDIRECT),
    # Master reports
    ("reports:master_reports", False, "get", EVERYONE_OK),
    *[
        (f"reports:{name}{suffix}", False, "get", EVERYONE_OK)
        for name in ("item_list", "supplier_list", "bank_list")
        for suffix in ("", "_export")
    ],
]
PERMISSION_CASES += WEEK1_CASES


# --- Week 2: accounting ---------------------------------------------------------------------------


def _build_acc_master(model_code):
    def build(request):
        from apps.accounting import models as m
        from apps.accounting.services import ensure_chart

        ensure_chart()
        n = _week1_counter()
        if model_code == "account":
            return m.Account.objects.create(
                code=f"9{n:03d}", name=f"Test account {n}", group=m.AccountGroup.objects.get(code="6000")
            )
        if model_code == "account_group":
            return m.AccountGroup.objects.create(code=f"G{n}", name=f"Test group {n}", account_type="EXPENSE")
        if model_code == "voucher_type":
            return m.VoucherType.objects.create(code=f"T{n}", name=f"Test type {n}", prefix=f"T{n}")
        return m.BankAccountType.objects.create(code=f"B{n}", name=f"Test bank type {n}")

    return build


def _build_draft_voucher(request):
    """A draft created by another manager, so the tested role is never its maker."""
    from decimal import Decimal

    from django.utils import timezone

    from apps.accounting import services as gl
    from apps.accounting.models import Account, VoucherType

    gl.ensure_chart()
    maker = request.getfixturevalue("make_employee")(role=MANAGER)
    return gl.create_voucher(
        actor=maker,
        voucher_type=VoucherType.objects.get(code="JV"),
        voucher_date=timezone.localdate(),
        narration="Matrix test",
        lines=[
            {"account": Account.objects.get(code=gl.CASH), "debit": Decimal("10")},
            {"account": Account.objects.get(code=gl.BANK), "credit": Decimal("10")},
        ],
    )


for _code in ("account", "account_group", "voucher_type", "bank_account_type"):
    WEEK1_BUILDERS[_code] = _build_acc_master(_code)
WEEK1_BUILDERS["voucher_draft"] = _build_draft_voucher

DRAFT = ("obj", "voucher_draft")
ACCOUNTING_CASES = [
    *_master_cases("accounting", "account", MANAGERS_ONLY, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("accounting", "account_group", MANAGERS_ONLY, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("accounting", "voucher_type", MANAGERS_ONLY, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("accounting", "bank_account_type", MANAGERS_ONLY, MANAGERS_ONLY, MANAGERS_REDIRECT),
    ("accounting:voucher_list", False, "get", MANAGERS_ONLY),
    ("accounting:voucher_create", False, "get", MANAGERS_ONLY),
    ("accounting:voucher_create", False, "post", MANAGERS_ONLY),
    ("accounting:voucher_detail", DRAFT, "get", MANAGERS_ONLY),
    ("accounting:voucher_post", DRAFT, "get", POST_ONLY),
    ("accounting:voucher_post", DRAFT, "post", MANAGERS_REDIRECT),
    ("accounting:voucher_reverse", DRAFT, "post", MANAGERS_REDIRECT),  # a draft cannot be reversed: message
    ("accounting:voucher_delete", DRAFT, "post", MANAGERS_REDIRECT),
    ("reports:account_reports", False, "get", MANAGERS_ONLY),
    *[
        (f"reports:{n}{x}", False, "get", MANAGERS_ONLY)
        for n in ("journal", "ledger", "trial_balance")
        for x in ("", "_export")
    ],
]
PERMISSION_CASES += ACCOUNTING_CASES


# --- Week 2: procurement documents ----------------------------------------------------------------
def _build_procurement(kind):
    def build(request):
        from decimal import Decimal

        from django.utils import timezone

        from apps.accounting import services as gl
        from apps.accounting.models import Account
        from apps.purchasing import procurement as svc

        make_employee = request.getfixturevalue("make_employee")
        creator, approver = make_employee(role=STAFF), make_employee(role=ADMIN)
        if kind in ("pr_submitted", "cs_open"):
            pr = svc.create_requisition(
                actor=creator,
                department="Feed mill",
                purpose="Test",
                lines=[{"product": request.getfixturevalue("make_product")(), "quantity": 3}],
            )
            svc.submit_requisition(actor=creator, pr=pr)
            if kind == "pr_submitted":
                return pr
            svc.approve_requisition(actor=approver, pr=pr)
            cs = svc.create_statement(actor=creator, pr=pr)
            svc.add_quotation(
                actor=creator,
                cs=cs,
                supplier=request.getfixturevalue("make_supplier")(),
                prices={pr.lines.get().pk: Decimal("10")},
            )
            return cs
        receipt = _build_object(request, "grn")
        today = timezone.localdate()
        invoice = svc.create_invoice(
            actor=approver, receipt=receipt, supplier_invoice_no="T-1", invoice_date=today, due_date=today
        )
        if kind == "invoice":
            return invoice
        if kind == "supplier_owed":
            return invoice.supplier
        gl.ensure_chart()
        return svc.pay_supplier(
            actor=approver,
            supplier=invoice.supplier,
            bank_account=Account.objects.get(code=gl.BANK),
            payment_date=today,
            allocations={invoice.pk: Decimal("1")},
        )

    return build


for _kind in ("pr_submitted", "cs_open", "invoice", "supplier_owed", "payment"):
    WEEK1_BUILDERS[_kind] = _build_procurement(_kind)

PR, CS = ("obj", "pr_submitted"), ("obj", "cs_open")
INVOICE, OWED, PAYMENT = ("obj", "invoice"), ("obj", "supplier_owed"), ("obj", "payment")
PROCUREMENT_CASES = [
    ("purchasing:pr_list", False, "get", EVERYONE_OK),
    ("purchasing:pr_create", False, "get", EVERYONE_OK),
    ("purchasing:pr_create", False, "post", EVERYONE_OK),
    ("purchasing:pr_detail", PR, "get", EVERYONE_OK),
    *[(f"purchasing:{n}", PR, "get", POST_ONLY) for n in ("pr_submit", "pr_approve", "pr_reject", "pr_cancel")],
    ("purchasing:pr_submit", PR, "post", ALL_REDIRECT),  # not the requester: refused with a message
    ("purchasing:pr_cancel", PR, "post", ALL_REDIRECT),
    ("purchasing:pr_approve", PR, "post", MANAGERS_REDIRECT),
    ("purchasing:pr_reject", PR, "post", MANAGERS_REDIRECT),  # no reason: message
    ("purchasing:cs_create", PR, "get", POST_ONLY),
    ("purchasing:cs_create", PR, "post", ALL_REDIRECT),  # not approved yet: message
    ("purchasing:cs_list", False, "get", EVERYONE_OK),
    ("purchasing:cs_detail", CS, "get", EVERYONE_OK),
    ("purchasing:cs_quote", CS, "get", EVERYONE_OK),
    ("purchasing:cs_quote", CS, "post", EVERYONE_OK),
    ("purchasing:cs_choose", CS, "get", POST_ONLY),
    ("purchasing:cs_choose", CS, "post", MANAGERS_REDIRECT),
    ("purchasing:pi_list", False, "get", MANAGERS_ONLY),
    ("purchasing:pi_create", GRN, "get", MANAGERS_ONLY),
    ("purchasing:pi_create", GRN, "post", MANAGERS_ONLY),
    ("purchasing:pi_detail", INVOICE, "get", MANAGERS_ONLY),
    ("purchasing:sp_list", False, "get", MANAGERS_ONLY),
    ("purchasing:sp_create", OWED, "get", MANAGERS_ONLY),
    ("purchasing:sp_create", OWED, "post", MANAGERS_ONLY),
    ("purchasing:sp_detail", PAYMENT, "get", MANAGERS_ONLY),
]
PERMISSION_CASES += PROCUREMENT_CASES


# --- Week 2: sales ----------------------------------------------------------------------------------------
def _build_sales(kind):
    def build(request):
        from decimal import Decimal

        from django.utils import timezone

        from apps.catalog.models import ItemGroup
        from apps.inventory.models import Reason
        from apps.inventory.services import adjust_stock
        from apps.sales import services as svc
        from apps.sales.models import Customer, SalesPrice

        n = _week1_counter()
        today = timezone.localdate()
        make_employee = request.getfixturevalue("make_employee")
        creator, approver = make_employee(role=STAFF), make_employee(role=ADMIN)
        customer = Customer.objects.create(code=f"MC-{n}", name=f"Matrix customer {n}", credit_limit=Decimal("1000000"))
        if kind == "customer":
            return customer
        if kind == "sales_price":
            return SalesPrice.objects.create(
                product=request.getfixturevalue("make_product")(), price=Decimal("9"), effective_from=today
            )
        if kind == "booking":
            group, _ = ItemGroup.objects.get_or_create(code="DOC", defaults={"name": "Day-old chicks"})
            chick = request.getfixturevalue("make_product")(
                category=request.getfixturevalue("make_category")(item_group=group)
            )
            return svc.create_booking(actor=creator, customer=customer, product=chick, hatch_date=today, quantity=10)
        product = request.getfixturevalue("make_product")()
        adjust_stock(actor=approver, product=product, direction="IN", quantity=20, reason=Reason.OPENING_BALANCE)
        order = svc.create_feed_order(
            actor=creator, customer=customer, order_date=today, lines=[{"product": product, "quantity": 5}]
        )
        svc.submit_order(actor=creator, order=order)
        if kind == "order_submitted":
            return order
        svc.approve_order(actor=approver, order=order)
        if kind == "order_approved":
            return order
        delivery = svc.create_delivery(
            actor=creator, order=order, quantities={order.lines.get().pk: 5}, delivery_date=today
        )
        if kind == "delivery":
            return delivery
        return svc.create_invoice(actor=approver, delivery=delivery, invoice_date=today, due_date=today)

    return build


for _kind in ("customer", "sales_price", "booking", "order_submitted", "order_approved", "delivery", "sales_invoice"):
    WEEK1_BUILDERS[_kind] = _build_sales(_kind)

BOOKING, SO_SUB, SO_APP = ("obj", "booking"), ("obj", "order_submitted"), ("obj", "order_approved")
DELIVERY, S_INVOICE = ("obj", "delivery"), ("obj", "sales_invoice")
SALES_CASES = [
    *_master_cases("sales", "customer", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("sales", "sales_price", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    ("sales:booking_list", False, "get", EVERYONE_OK),
    ("sales:booking_create", False, "get", EVERYONE_OK),
    ("sales:booking_create", False, "post", EVERYONE_OK),
    ("sales:booking_cancel", BOOKING, "get", POST_ONLY),
    ("sales:booking_cancel", BOOKING, "post", ALL_REDIRECT),
    ("sales:booking_order", BOOKING, "get", POST_ONLY),
    ("sales:booking_order", BOOKING, "post", ALL_REDIRECT),  # not confirmed yet: message
    ("sales:distribution", False, "get", EVERYONE_OK),
    ("sales:distribution", False, "post", MANAGERS_ONLY),  # empty form comes back with errors
    ("sales:feed_orders", False, "get", EVERYONE_OK),
    ("sales:doc_orders", False, "get", EVERYONE_OK),
    ("sales:order_create", False, "get", EVERYONE_OK),
    ("sales:order_create", False, "post", EVERYONE_OK),
    ("sales:order_detail", SO_SUB, "get", EVERYONE_OK),
    *[(f"sales:order_{a}", SO_SUB, "get", POST_ONLY) for a in ("submit", "approve", "reject", "cancel")],
    ("sales:order_submit", SO_SUB, "post", ALL_REDIRECT),  # already submitted: message
    ("sales:order_cancel", SO_SUB, "post", ALL_REDIRECT),
    ("sales:order_approve", SO_SUB, "post", MANAGERS_REDIRECT),
    ("sales:order_reject", SO_SUB, "post", MANAGERS_REDIRECT),  # no reason: message
    ("sales:delivery_create", SO_APP, "get", EVERYONE_OK),
    ("sales:delivery_create", SO_APP, "post", EVERYONE_OK),
    ("sales:delivery_list", False, "get", EVERYONE_OK),
    ("sales:delivery_detail", DELIVERY, "get", EVERYONE_OK),
    ("sales:invoice_create", DELIVERY, "get", MANAGERS_ONLY),
    ("sales:invoice_create", DELIVERY, "post", MANAGERS_ONLY),
    ("sales:invoice_list", False, "get", MANAGERS_ONLY),
    ("sales:invoice_detail", S_INVOICE, "get", MANAGERS_ONLY),
    ("sales:receipt_create", S_INVOICE, "get", POST_ONLY),
    ("sales:receipt_create", S_INVOICE, "post", MANAGERS_REDIRECT),  # empty form: message
    ("reports:sales", False, "get", MANAGERS_ONLY),
    ("reports:sales_export", False, "get", MANAGERS_ONLY),
]
PERMISSION_CASES += SALES_CASES


# --- Week 3: transportation -------------------------------------------------------------------------------
def _build_transport(kind):
    def build(request):
        from datetime import timedelta

        from django.utils import timezone

        from apps.transport.models import CrewRole, TransportEmployee, TransportSchedule, Vehicle, VehicleType

        n = _week1_counter()
        today = timezone.localdate()
        vtype = VehicleType.objects.create(code=f"VT{n}", name=f"Type {n}")
        if kind == "vehicle_type":
            return vtype
        until = today + timedelta(days=365)
        vehicle = Vehicle.objects.create(
            registration_no=f"MX-{n:05d}",
            vehicle_type=vtype,
            capacity_kg=1000,
            fitness_expiry=until,
            tax_token_expiry=until,
            insurance_expiry=until,
            route_permit_expiry=until,
        )
        if kind == "vehicle":
            return vehicle
        if kind == "crew":
            employee = request.getfixturevalue("make_employee")(role=EMP).employee_record
            return TransportEmployee.objects.create(employee=employee, crew_role=CrewRole.HELPER)
        return TransportSchedule.objects.create(
            vehicle=vehicle,
            start_date=today,
            end_date=today,
            purpose="Matrix",
            created_by=request.getfixturevalue("make_employee")(role=ADMIN),
        )

    return build


for _kind in ("vehicle_type", "vehicle", "crew", "schedule"):
    WEEK1_BUILDERS[_kind] = _build_transport(_kind)

TRANSPORT_CASES = [
    *_master_cases("transport", "vehicle", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("transport", "vehicle_type", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    *_master_cases("transport", "crew", EVERYONE_OK, MANAGERS_ONLY, MANAGERS_REDIRECT),
    ("transport:schedule_list", False, "get", EVERYONE_OK),
    ("transport:schedule_create", False, "get", MANAGERS_ONLY),
    ("transport:schedule_create", False, "post", MANAGERS_ONLY),
    ("transport:schedule_cancel", ("obj", "schedule"), "get", POST_ONLY),
    ("transport:schedule_cancel", ("obj", "schedule"), "post", MANAGERS_REDIRECT),
    ("transport:expense_list", False, "get", MANAGERS_ONLY),
    ("transport:expense_create", False, "get", MANAGERS_ONLY),
    ("transport:expense_create", False, "post", MANAGERS_ONLY),
    ("transport:rent_list", False, "get", MANAGERS_ONLY),
    ("transport:rent_create", False, "get", MANAGERS_ONLY),
    ("transport:rent_create", False, "post", MANAGERS_ONLY),
]
PERMISSION_CASES += TRANSPORT_CASES


# --- Week 3: distribution ---------------------------------------------------------------------------------
def _build_trip(request):
    from django.utils import timezone

    from apps.distribution.services import create_trip

    delivery = _build_sales("delivery")(request)
    actor = request.getfixturevalue("make_employee")(role=STAFF)
    return create_trip(actor=actor, trip_date=timezone.localdate(), route="Matrix route", deliveries=[delivery])


WEEK1_BUILDERS["trip"] = _build_trip
TRIP = ("obj", "trip")
DISTRIBUTION_CASES = [
    ("distribution:trip_list", False, "get", EVERYONE_OK),
    ("distribution:trip_create", False, "get", EVERYONE_OK),
    ("distribution:trip_create", False, "post", EVERYONE_OK),  # empty form comes back with errors
    ("distribution:trip_detail", TRIP, "get", EVERYONE_OK),
    *[(f"distribution:trip_{a}", TRIP, "get", POST_ONLY) for a in ("assign", "dispatch", "complete", "cancel")],
    ("distribution:trip_assign", TRIP, "post", MANAGERS_REDIRECT),  # empty form: message
    ("distribution:trip_dispatch", TRIP, "post", ALL_REDIRECT),  # no vehicle yet: message
    ("distribution:trip_complete", TRIP, "post", ALL_REDIRECT),  # no distance: message
    ("distribution:trip_cancel", TRIP, "post", ALL_REDIRECT),
    ("distribution:vehicle_board", False, "get", MANAGERS_ONLY),
    ("distribution:bill_list", False, "get", MANAGERS_ONLY),
    ("distribution:bill_create", TRIP, "get", MANAGERS_ONLY),
    ("distribution:bill_create", TRIP, "post", MANAGERS_ONLY),  # empty form comes back with errors
]
PERMISSION_CASES += DISTRIBUTION_CASES


# --- Week 3: IT support -------------------------------------------------------------------------------------
# Everyone raises tickets and sees their own; another person's ticket answers 404 (its existence is not
# revealed). The ticket used here was raised by a separate staff member, so only IT (Administrators) sees it.
def _build_ticket(request):
    from apps.support.services import raise_ticket

    requester = request.getfixturevalue("make_employee")(role=STAFF)
    return raise_ticket(actor=requester, title="Matrix", description="Matrix", category="OTHER", priority="LOW")


WEEK1_BUILDERS["ticket"] = _build_ticket
TICKET = ("obj", "ticket")
ALL_FIVE_OK = {"anon": LOGIN, ADMIN: OK, MANAGER: OK, STAFF: OK, HR: OK, EMP: OK}
IT_ONLY = {"anon": LOGIN, ADMIN: OK, MANAGER: FORBIDDEN, STAFF: FORBIDDEN, HR: FORBIDDEN, EMP: FORBIDDEN}
IT_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: FORBIDDEN, STAFF: FORBIDDEN, HR: FORBIDDEN, EMP: FORBIDDEN}
OWN_ONLY = {"anon": LOGIN, ADMIN: OK, MANAGER: NOT_FOUND, STAFF: NOT_FOUND, HR: NOT_FOUND, EMP: NOT_FOUND}
OWN_REDIRECT = {"anon": LOGIN, ADMIN: REDIRECT, MANAGER: NOT_FOUND, STAFF: NOT_FOUND, HR: NOT_FOUND, EMP: NOT_FOUND}
SUPPORT_CASES = [
    ("support:my_tickets", False, "get", ALL_FIVE_OK),
    ("support:ticket_create", False, "get", ALL_FIVE_OK),
    ("support:ticket_create", False, "post", ALL_FIVE_OK),  # empty form comes back with errors
    ("support:ticket_desk", False, "get", IT_ONLY),
    ("support:ticket_detail", TICKET, "get", OWN_ONLY),
    *[
        (f"support:ticket_{a}", TICKET, "get", POST_ONLY)
        for a in ("assign", "start", "resolve", "close", "reopen", "comment")
    ],
    ("support:ticket_assign", TICKET, "post", IT_REDIRECT),  # nobody chosen: message
    ("support:ticket_start", TICKET, "post", IT_REDIRECT),  # not assigned yet: message
    ("support:ticket_resolve", TICKET, "post", IT_REDIRECT),  # no resolution: message
    ("support:ticket_close", TICKET, "post", OWN_REDIRECT),  # admin is not the requester: message
    ("support:ticket_reopen", TICKET, "post", OWN_REDIRECT),
    ("support:ticket_comment", TICKET, "post", OWN_REDIRECT),  # empty comment: message
]
PERMISSION_CASES += SUPPORT_CASES


# --- Week 3: reports ----------------------------------------------------------------------------------------
WEEK3_REPORT_CASES = [
    *[
        (f"reports:{n}{x}", False, "get", MANAGERS_ONLY)
        for n in ("profit_loss", "balance_sheet", "distribution", "transport_costs")
        for x in ("", "_export")
    ],
    ("reports:transport_papers", False, "get", EVERYONE_OK),  # drivers' and vehicles' papers: no money
    ("reports:transport_papers_export", False, "get", EVERYONE_OK),
    ("reports:transport_reports", False, "get", EVERYONE_OK),  # staff see the papers report only
]
PERMISSION_CASES += WEEK3_REPORT_CASES

# --- The Phase 2 roles on every other URL: default deny -------------------------------------
# HR Officers and General Employees get 403 on every row not listed here (405 where the URL only accepts
# POST). Requisition rows use a requisition raised by someone else, so "own requisitions only" is tested too.
NEW_ROLE_ACCESS = {
    ("core:dashboard", None, "get"): OK,
    ("core:module", "inventory", "get"): OK,  # for their own store requisitions
    # Reports: no report permission, so 403 before the "not built yet" 404
    ("core:module", "no-such-module", "get"): NOT_FOUND,
    ("accounts:login", None, "get"): REDIRECT,
    ("accounts:logout", None, "post"): REDIRECT,
    ("accounts:password_change", None, "get"): OK,
    ("accounts:profile", None, "get"): OK,
    ("requisitions:sr_list", None, "get"): OK,  # shows only their own
    ("requisitions:sr_create", None, "get"): OK,
    ("requisitions:sr_create", None, "post"): OK,
    ("api:token", None, "post"): BAD_REQUEST,  # open to everyone (it is the login)
    ("api:logout", None, "delete"): NO_CONTENT,
    ("api:me", None, "get"): OK,
    ("api:product-list", None, "post"): NOT_ALLOWED,  # read-only endpoint: 405 before any role check
}


def _with_new_roles(cases):
    result = []
    for name, arg, method, expectations in cases:
        expectations = dict(expectations)
        key = (name, arg if isinstance(arg, str) else None, method)
        default = NOT_ALLOWED if expectations.get(ADMIN) == NOT_ALLOWED else FORBIDDEN
        if name.startswith("api:"):
            expectations.setdefault("anon", UNAUTH)
        for role in (HR, EMP):
            expectations.setdefault(role, NEW_ROLE_ACCESS.get(key, default))
        result.append((name, arg, method, expectations))
    return result


PERMISSION_CASES = _with_new_roles(PERMISSION_CASES)

# Third-party / framework URL namespaces that are not part of the role matrix.
IGNORED_NAMESPACES = {"admin"}


def _all_project_url_names(resolver=None, namespace=""):
    resolver = resolver or get_resolver()
    names = set()
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLResolver):
            ns = pattern.namespace or ""
            if ns in IGNORED_NAMESPACES:
                continue
            full_ns = f"{namespace}:{ns}" if namespace and ns else (ns or namespace)
            names |= _all_project_url_names(pattern, full_ns)
        elif isinstance(pattern, URLPattern) and pattern.name:
            names.add(f"{namespace}:{pattern.name}" if namespace else pattern.name)
    return names


def test_every_url_is_covered():
    covered = {name for name, *_ in PERMISSION_CASES}
    missing = _all_project_url_names() - covered
    assert not missing, f"URLs without a permission-matrix test: {sorted(missing)}"


def _expand():
    for name, needs_pk, method, expectations in PERMISSION_CASES:
        for who, expected in expectations.items():
            yield pytest.param(name, needs_pk, method, who, expected, id=f"{name}-{method}-{who}")


@pytest.mark.django_db
@pytest.mark.parametrize("url_name, needs_pk, method, who, expected", list(_expand()))
def test_permission_matrix(request, client, make_employee, url_name, needs_pk, method, who, expected):
    target = make_employee(role=STAFF)
    if needs_pk is True:
        args = [target.pk]
    elif isinstance(needs_pk, tuple):
        args = [_build_object(request, needs_pk[1]).pk]
    elif isinstance(needs_pk, str):
        args = [needs_pk]
    else:
        args = []
    url = reverse(url_name, args=args)
    if who not in ("anon",):
        client.force_login(make_employee(role=who))

    if url_name.startswith("api:") and method != "get":
        response = getattr(client, method)(url, "{}", content_type="application/json")
    else:
        response = getattr(client, method)(url, {})

    if expected == LOGIN:
        assert response.status_code == 302 and reverse("accounts:login") in response.url
    elif expected == REDIRECT:
        assert response.status_code == 302
    else:
        assert response.status_code == expected


@pytest.mark.django_db
def test_inactive_user_session_is_rejected_everywhere(client, make_employee):
    user = make_employee(role=ADMIN)
    client.force_login(user)
    user.is_active = False
    user.save()
    for name in ["core:dashboard", "accounts:employee_list", "accounts:profile"]:
        response = client.get(reverse(name))
        assert response.status_code == 302 and reverse("accounts:login") in response.url
