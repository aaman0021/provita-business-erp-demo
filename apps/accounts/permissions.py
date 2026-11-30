"""Central permission map — the single source of truth for doc 03 (permission matrix).

Every web view (and, from week 3, every API view) checks permissions through `can()`.
Templates may call `can()` only to hide buttons; hiding is never relied on for security.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import Role

ADMIN, MANAGER, STAFF = Role.ADMIN, Role.MANAGER, Role.STAFF
HR_OFFICER, EMPLOYEE = Role.HR_OFFICER, Role.EMPLOYEE
EVERY_ROLE = frozenset(Role.values)
# The operational roles: Masters, Inventory and Procurement work. HR Officers and General Employees
# get none of it unless an action lists them explicitly (default deny).
ALL_ROLES = frozenset({ADMIN, MANAGER, STAFF})
ADMIN_ONLY = frozenset({ADMIN})
ADMIN_MANAGER = frozenset({ADMIN, MANAGER})
ADMIN_HR = frozenset({ADMIN, HR_OFFICER})
# Roles that may raise store requisitions for themselves.
REQUESTERS = ALL_ROLES | {HR_OFFICER, EMPLOYEE}

# action code -> roles allowed (before object-level rules)
PERMISSIONS: dict[str, frozenset] = {
    # Authentication & user accounts
    "account.self": EVERY_ROLE,
    "user.view": ADMIN_ONLY,
    "user.create": ADMIN_ONLY,
    "user.update": ADMIN_ONLY,
    "user.change_role": ADMIN_ONLY,
    "user.deactivate": ADMIN_ONLY,
    "user.reset_password": ADMIN_ONLY,
    # HR records (Phase 2)
    "employee.view_directory": EVERY_ROLE,
    "employee.view": ADMIN_HR,
    "employee.manage": ADMIN_HR,
    "org.manage": ADMIN_HR,
    "role.view": ADMIN_ONLY,
    # Dashboard
    "dashboard.view": EVERY_ROLE,
    "finance.view": ADMIN_MANAGER,
    # Products & categories
    "product.view": ALL_ROLES,
    "category.manage": ADMIN_MANAGER,
    "product.create": ADMIN_MANAGER,
    "product.update": ADMIN_MANAGER,
    "product.deactivate": ADMIN_MANAGER,
    # Suppliers
    "supplier.view": ALL_ROLES,
    "supplier.manage": ADMIN_MANAGER,
    "supplier.deactivate": ADMIN_MANAGER,
    # Inventory
    "stock.view": ALL_ROLES,
    "stock.issue": ALL_ROLES,
    "stock.adjust": ALL_ROLES,
    # Purchasing
    "purchase.view": ALL_ROLES,
    "purchase.create": ALL_ROLES,
    "purchase.edit_draft": ALL_ROLES,
    "purchase.submit": ALL_ROLES,
    "purchase.approve": ADMIN_MANAGER,
    "purchase.receive": ALL_ROLES,
    "purchase.close": ADMIN_MANAGER,
    "purchase.cancel": ADMIN_MANAGER,
    # Store requisitions (added in step 6). Requesters outside the store see only their own.
    "requisition.view": REQUESTERS,
    "requisition.view_all": ALL_ROLES,
    "requisition.create": REQUESTERS,
    "requisition.edit_draft": REQUESTERS,
    "requisition.submit": REQUESTERS,
    "requisition.approve": ADMIN_MANAGER,
    "requisition.issue": ALL_ROLES,
    "requisition.cancel": REQUESTERS,
    "requisition.close": ADMIN_MANAGER,
    # Reports & activity log
    "report.low_stock": ALL_ROLES,
    "report.movements": ALL_ROLES,
    "report.valuation": ADMIN_MANAGER,
    "report.purchases": ADMIN_MANAGER,
    "report.export": ALL_ROLES,
    "audit.view_business": ADMIN_MANAGER,
    "audit.view_security": ADMIN_ONLY,
    # --- Owner's 10-module structure (2026-11-15). These open the planned modules and menus; each
    # gets its finer actions (create, approve, post…) when the screens are built. Default deny:
    # HR Officers and General Employees get only IT Support.
    "warehouse.view": ALL_ROLES,
    "warehouse.manage": ADMIN_MANAGER,
    "approval_policy.manage": ADMIN_ONLY,
    "master.view": ALL_ROLES,  # item groups, banks, terms & conditions
    "master.manage": ADMIN_MANAGER,
    "sales_person.view": ADMIN_MANAGER,
    "sales_person.manage": ADMIN_MANAGER,
    "stock.transfer": ALL_ROLES,  # putaway and transfers between warehouses
    "stock.damage": ALL_ROLES,
    "purchase.requisition": ALL_ROLES,
    "purchase.invoice": ADMIN_MANAGER,
    "supplier.payment": ADMIN_MANAGER,
    "accounting.view": ADMIN_MANAGER,
    "accounting.manage": ADMIN_MANAGER,  # chart of accounts, voucher and bank account types
    "voucher.create": ADMIN_MANAGER,
    "voucher.post": ADMIN_MANAGER,  # never one's own voucher (maker–checker, D15)
    "voucher.reverse": ADMIN_MANAGER,
    # Sales (week 2): store staff take orders and dispatch; Managers set prices, approve and invoice.
    "sales.view": ALL_ROLES,
    "customer.view": ALL_ROLES,
    "customer.manage": ADMIN_MANAGER,
    "sales.price": ADMIN_MANAGER,
    "sales.booking": ALL_ROLES,
    "sales.distribute": ADMIN_MANAGER,
    "sales.order": ALL_ROLES,
    "sales.approve": ADMIN_MANAGER,  # never one's own order (Administrators exempt, D6)
    "sales.deliver": ALL_ROLES,
    "sales.invoice": ADMIN_MANAGER,
    "sales.receipt": ADMIN_MANAGER,
    "report.sales": ADMIN_MANAGER,
    "distribution.view": ALL_ROLES,
    "distribution.manage": ALL_ROLES,  # trips: group deliveries, dispatch, confirm delivery
    "report.distribution": ADMIN_MANAGER,
    "transport.view": ALL_ROLES,
    "transport.manage": ADMIN_MANAGER,  # vehicles, crew, schedule
    "transport.expense": ADMIN_MANAGER,  # expenses and rent post to the books
    "report.transport": ADMIN_MANAGER,
    "support.view": EVERY_ROLE,  # every employee can raise an IT ticket (and sees only their own)
    "support.manage": ADMIN_ONLY,  # IT support: the ticket desk
}


# --- Object-level rules ------------------------------------------------------
# Each takes (user, obj) and returns True if allowed. They run only when an object is given.


def _not_self(user, obj) -> bool:
    """Admins cannot change their own role or deactivate themselves (BR-19)."""
    return obj is None or obj.pk != user.pk


def _own_draft_unless_manager(user, obj) -> bool:
    """Staff may edit/submit only their own draft POs (doc 03, note 4)."""
    return user.role in ADMIN_MANAGER or obj.created_by_id == user.pk


def _own_unless_view_all(user, obj) -> bool:
    """Requesters outside the store may open only their own requisitions."""
    return user.role in PERMISSIONS["requisition.view_all"] or obj.created_by_id == user.pk


def _not_own_po_unless_admin(user, obj) -> bool:
    """Nobody approves (or issues) their own document; admins are exempt (BR-13, D6)."""
    return user.role == ADMIN or obj.created_by_id != user.pk


OBJECT_RULES = {
    "user.change_role": _not_self,
    "user.deactivate": _not_self,
    "purchase.edit_draft": _own_draft_unless_manager,
    "purchase.submit": _own_draft_unless_manager,
    "purchase.approve": _not_own_po_unless_admin,
    "requisition.view": _own_unless_view_all,
    "requisition.edit_draft": _own_draft_unless_manager,
    "requisition.submit": _own_draft_unless_manager,
    "requisition.cancel": _own_draft_unless_manager,
    "requisition.approve": _not_own_po_unless_admin,
    "requisition.issue": _not_own_po_unless_admin,
}


def can(user, action: str, obj=None) -> bool:
    """Return True if `user` may perform `action` (optionally on `obj`)."""
    if action not in PERMISSIONS:
        raise ValueError(f"Unknown permission action: {action!r}")
    if user is None or not user.is_authenticated or not user.is_active:
        return False
    if user.role not in PERMISSIONS[action]:
        return False
    rule = OBJECT_RULES.get(action)
    if rule is not None and obj is not None:
        return rule(user, obj)
    return True


def ensure_can(user, action: str, obj=None) -> None:
    """Raise PermissionDenied (HTTP 403) unless `can()` allows the action."""
    if not can(user, action, obj):
        raise PermissionDenied


def require_permission(action: str):
    """View decorator: login required, then the role must be allowed `action`."""
    if action not in PERMISSIONS:
        raise ValueError(f"Unknown permission action: {action!r}")

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            ensure_can(request.user, action)
            return view_func(request, *args, **kwargs)

        wrapper.required_permission = action
        return wrapper

    return decorator
