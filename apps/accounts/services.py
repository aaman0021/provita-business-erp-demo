"""Business logic for employee accounts. Views stay thin and call these functions."""

import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.audit.models import Action
from apps.audit.services import diff, log_activity, snapshot
from apps.core.exceptions import BusinessRuleError
from apps.core.services import apply_changes, set_active_with_log

from .models import (
    LEFT_STATUSES,
    WORKING_STATUSES,
    Department,
    Designation,
    Employee,
    Role,
    User,
    normalize_employee_id,
)
from .permissions import ensure_can

# Fields an administrator may edit after creation. employee_id is deliberately excluded:
# it is the login identifier and stays fixed so the audit trail is easy to follow.
EDITABLE_FIELDS = ("full_name", "email", "role")


# --- Login throttling (FR-AUTH-03) --------------------------------------------


def register_failed_login(employee_id: str, request=None) -> None:
    """Count a failed login; lock the account after too many failures in a row."""
    employee_id = normalize_employee_id(employee_id)
    user = User.objects.filter(employee_id=employee_id).first()
    log_activity(
        action=Action.LOGIN_FAILED,
        actor_employee_id=employee_id,
        entity=user,
        request=request,
    )
    if user is None or not user.is_active:
        return
    max_attempts, lock_minutes = User.lockout_settings()
    User.objects.filter(pk=user.pk).update(failed_login_count=F("failed_login_count") + 1)
    user.refresh_from_db(fields=["failed_login_count"])
    if user.failed_login_count >= max_attempts:
        User.objects.filter(pk=user.pk).update(
            locked_until=timezone.now() + timedelta(minutes=lock_minutes), failed_login_count=0
        )
        log_activity(action=Action.ACCOUNT_LOCKED, actor_employee_id=employee_id, entity=user, request=request)


def clear_expired_lock(user: User) -> None:
    if user.locked_until and not user.is_locked():
        User.objects.filter(pk=user.pk).update(locked_until=None, failed_login_count=0)
        user.locked_until = None
        user.failed_login_count = 0


def register_successful_login(user: User) -> None:
    if user.failed_login_count or user.locked_until:
        User.objects.filter(pk=user.pk).update(failed_login_count=0, locked_until=None)


# --- Employee ID suggestion -----------------------------------------------------


def suggest_next_employee_id() -> str:
    """Suggest the next ID such as PG-0007, based on the highest existing number with the prefix."""
    prefix = normalize_employee_id(settings.EMPLOYEE_ID_PREFIX)
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    highest = 0
    used = list(User.objects.filter(employee_id__startswith=prefix).values_list("employee_id", flat=True))
    used += Employee.objects.filter(employee_id__startswith=prefix).values_list("employee_id", flat=True)
    for employee_id in used:
        match = pattern.match(employee_id)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:04d}"


# --- Administrator actions --------------------------------------------------------


def _check_record_email(email: str, exclude_pk=None) -> None:
    """An email may belong to one employee only (HR records include people without a login)."""
    if email and Employee.objects.filter(email__iexact=email).exclude(pk=exclude_pk).exists():
        raise BusinessRuleError("Another employee record already uses this email address.")


def _ensure_another_active_admin(user: User) -> None:
    """Block changes that would leave the system without an active Administrator (BR-19)."""
    other_admins = User.objects.select_for_update().filter(role=Role.ADMIN, is_active=True).exclude(pk=user.pk)
    if not other_admins.exists():
        raise BusinessRuleError("This is the last active Administrator. Create another Administrator first.")


@transaction.atomic
def create_employee(*, actor: User, password: str, request=None, **fields) -> User:
    """Create a login account for an employee, with a temporary password.

    The account is linked to the HR record with the same Employee ID. If there is no HR record yet, a
    basic one is created from the account details (HR can complete it later). Name and email come from
    an existing HR record, so the two never disagree.
    """
    ensure_can(actor, "user.create")
    employee_id = normalize_employee_id(fields.pop("employee_id"))
    record = Employee.objects.select_for_update().filter(employee_id=employee_id).first()
    if record is not None:
        if record.account is not None:
            raise BusinessRuleError(f"{record.employee_id} already has a login account.")
        if record.has_left:
            raise BusinessRuleError(
                f"{record.full_name} has {record.get_status_display().lower()}; a login account cannot be created."
            )
        fields["full_name"] = record.full_name
        fields["email"] = fields.get("email") or record.email
    else:
        record = Employee(employee_id=employee_id, full_name=fields.get("full_name", ""), email=fields.get("email", ""))
        _check_record_email(record.email)
        record.full_clean()
        record.save()
        log_activity(actor=actor, action=Action.CREATE, entity=record, request=request)
    user = User.objects.create_user(
        employee_id=employee_id,
        password=password,
        must_change_password=settings.FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN,
        employee_record=record,
        **{k: v for k, v in fields.items() if k in EDITABLE_FIELDS},
    )
    log_activity(
        actor=actor,
        action=Action.CREATE,
        entity=user,
        changes={"role": [None, user.role]},
        request=request,
    )
    return user


@transaction.atomic
def update_employee(*, actor: User, user: User, data: dict, request=None) -> User:
    """Update an employee's details and/or role, with the self/last-admin safeguards."""
    ensure_can(actor, "user.update")
    user = User.objects.select_for_update().get(pk=user.pk)
    before = snapshot(user, EDITABLE_FIELDS)

    new_role = data.get("role", user.role)
    if new_role != user.role:
        ensure_can(actor, "user.change_role")
        if user.pk == actor.pk:
            raise BusinessRuleError("You cannot change your own role.")
        if user.role == Role.ADMIN and user.is_active:
            _ensure_another_active_admin(user)

    for field in EDITABLE_FIELDS:
        if field in data:
            setattr(user, field, data[field])
    user.full_clean(exclude=["password"])
    if user.email != before["email"]:
        _check_record_email(user.email, exclude_pk=user.employee_record_id)
    user.save()
    _sync_record_from_account(user)

    changes = diff(before, snapshot(user, EDITABLE_FIELDS))
    role_change = changes.pop("role", None)
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=user, changes=changes, request=request)
    if role_change:
        log_activity(
            actor=actor, action=Action.ROLE_CHANGE, entity=user, changes={"role": role_change}, request=request
        )
    return user


@transaction.atomic
def set_employee_active(*, actor: User, user: User, active: bool, request=None) -> User:
    """Deactivate or reactivate an account. Deactivated employees are logged out on their next request."""
    ensure_can(actor, "user.deactivate")
    user = User.objects.select_for_update().get(pk=user.pk)
    if user.is_active == active:
        return user
    if not active:
        if user.pk == actor.pk:
            raise BusinessRuleError("You cannot deactivate your own account.")
        if user.role == Role.ADMIN:
            _ensure_another_active_admin(user)
    elif user.employee_record_id and user.employee_record.has_left:
        raise BusinessRuleError(
            f"{user.full_name} has {user.employee_record.get_status_display().lower()}. "
            "Change their employment status first."
        )
    user.is_active = active
    if active:
        user.failed_login_count = 0
        user.locked_until = None
    user.save(update_fields=["is_active", "failed_login_count", "locked_until"])
    log_activity(
        actor=actor,
        action=Action.REACTIVATE if active else Action.DEACTIVATE,
        entity=user,
        changes={"is_active": [str(not active), str(active)]},
        request=request,
    )
    return user


@transaction.atomic
def reset_employee_password(*, actor: User, user: User, new_password: str, request=None) -> User:
    """Set a temporary password, unlock the account, and force a change at next login."""
    ensure_can(actor, "user.reset_password")
    user = User.objects.select_for_update().get(pk=user.pk)
    user.set_password(new_password)
    user.must_change_password = settings.FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN
    user.failed_login_count = 0
    user.locked_until = None
    user.save(update_fields=["password", "must_change_password", "failed_login_count", "locked_until"])
    log_activity(actor=actor, action=Action.PASSWORD_RESET, entity=user, request=request)
    return user


def complete_own_password_change(*, user: User, request=None) -> None:
    """Called after an employee successfully changes their own password."""
    if user.must_change_password:
        User.objects.filter(pk=user.pk).update(must_change_password=False)
        user.must_change_password = False
    log_activity(actor=user, action=Action.PASSWORD_CHANGE, entity=user, request=request)


# --- HR records: departments, designations, employees (Phase 2) ---------------------

DEPARTMENT_FIELDS = ("code", "name", "parent", "description")
DESIGNATION_FIELDS = ("title", "description")
EMPLOYEE_FIELDS = (
    "full_name",
    "department",
    "designation",
    "reports_to",
    "email",
    "phone",
    "joining_date",
)


def _check_department_parent(department: Department) -> None:
    # Read the current state from the database, not from the (possibly stale) object we were given.
    if department.parent_id and not Department.objects.filter(pk=department.parent_id, is_active=True).exists():
        raise BusinessRuleError(f"'{department.parent}' is inactive. Choose an active parent department.")


@transaction.atomic
def create_department(*, actor: User, data: dict, request=None) -> Department:
    ensure_can(actor, "org.manage")
    department = Department(**{f: data[f] for f in DEPARTMENT_FIELDS if f in data})
    department.code = (department.code or "").strip().upper()
    _check_department_parent(department)
    department.full_clean()
    department.save()
    log_activity(actor=actor, action=Action.CREATE, entity=department, request=request)
    return department


@transaction.atomic
def update_department(*, actor: User, department: Department, data: dict, request=None) -> Department:
    ensure_can(actor, "org.manage")
    department = Department.objects.select_for_update().get(pk=department.pk)
    if "code" in data:
        data = {**data, "code": (data["code"] or "").strip().upper()}
    changes = apply_changes(department, data, DEPARTMENT_FIELDS)
    if "parent" in changes:
        _check_department_parent(department)
    department.full_clean()  # includes the no-loop check on the parent chain
    department.save()
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=department, changes=changes, request=request)
    return department


@transaction.atomic
def set_department_active(*, actor: User, department: Department, active: bool, request=None) -> Department:
    """A department with working employees or active sub-departments cannot be deactivated (BR-24)."""
    ensure_can(actor, "org.manage")
    department = Department.objects.select_for_update().get(pk=department.pk)
    if not active:
        people = department.employees.filter(status__in=WORKING_STATUSES).count()
        if people:
            raise BusinessRuleError(f"'{department}' still has {people} working employee(s). Move them first.")
        children = department.children.filter(is_active=True).count()
        if children:
            raise BusinessRuleError(f"'{department}' still has {children} active sub-department(s).")
    elif department.parent_id and not Department.objects.filter(pk=department.parent_id, is_active=True).exists():
        raise BusinessRuleError(f"Reactivate the parent department '{department.parent}' first.")
    return set_active_with_log(actor=actor, instance=department, active=active, request=request)


@transaction.atomic
def create_designation(*, actor: User, data: dict, request=None) -> Designation:
    ensure_can(actor, "org.manage")
    designation = Designation(**{f: data[f] for f in DESIGNATION_FIELDS if f in data})
    designation.full_clean()
    designation.save()
    log_activity(actor=actor, action=Action.CREATE, entity=designation, request=request)
    return designation


@transaction.atomic
def update_designation(*, actor: User, designation: Designation, data: dict, request=None) -> Designation:
    ensure_can(actor, "org.manage")
    designation = Designation.objects.select_for_update().get(pk=designation.pk)
    changes = apply_changes(designation, data, DESIGNATION_FIELDS)
    designation.full_clean()
    designation.save()
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=designation, changes=changes, request=request)
    return designation


@transaction.atomic
def set_designation_active(*, actor: User, designation: Designation, active: bool, request=None) -> Designation:
    """A designation held by working employees cannot be deactivated (BR-24)."""
    ensure_can(actor, "org.manage")
    designation = Designation.objects.select_for_update().get(pk=designation.pk)
    if not active:
        people = designation.employees.filter(status__in=WORKING_STATUSES).count()
        if people:
            raise BusinessRuleError(f"{people} working employee(s) still hold '{designation}'. Change them first.")
    return set_active_with_log(actor=actor, instance=designation, active=active, request=request)


def _check_employee_links(record: Employee, changed=None) -> None:
    """New or changed links must point to active departments/designations and a working manager.

    The checks read the database, so a department deactivated a moment ago cannot be assigned through a
    stale object (e.g. a form opened before the deactivation).
    """

    def wanted(field):
        return (changed is None or field in changed) and getattr(record, f"{field}_id")

    if wanted("department") and not Department.objects.filter(pk=record.department_id, is_active=True).exists():
        raise BusinessRuleError(f"Department '{record.department}' is inactive.")
    if wanted("designation") and not Designation.objects.filter(pk=record.designation_id, is_active=True).exists():
        raise BusinessRuleError(f"Designation '{record.designation}' is inactive.")
    if wanted("reports_to") and Employee.objects.filter(pk=record.reports_to_id, status__in=LEFT_STATUSES).exists():
        raise BusinessRuleError(f"{record.reports_to.full_name} has left and cannot be a line manager.")


def _sync_account_from_record(record: Employee) -> None:
    """Keep the login account's name and email equal to the HR record (the HR record is the owner)."""
    account = record.account
    if account is not None and (account.full_name != record.full_name or account.email != record.email):
        User.objects.filter(pk=account.pk).update(full_name=record.full_name, email=record.email)


def _sync_record_from_account(user: User) -> None:
    if user.employee_record_id:
        Employee.objects.filter(pk=user.employee_record_id).update(full_name=user.full_name, email=user.email)


@transaction.atomic
def create_employee_record(*, actor: User, data: dict, request=None) -> Employee:
    """Create the HR record of a new employee (no login account; see create_employee for that)."""
    ensure_can(actor, "employee.manage")
    record = Employee(
        employee_id=normalize_employee_id(data.get("employee_id")),
        **{f: data[f] for f in EMPLOYEE_FIELDS if f in data},
    )
    _check_employee_links(record)
    record.full_clean()
    record.save()
    log_activity(actor=actor, action=Action.CREATE, entity=record, request=request)
    return record


@transaction.atomic
def update_employee_record(*, actor: User, record: Employee, data: dict, request=None) -> Employee:
    """Update HR details. The Employee ID is fixed (it is also the login ID)."""
    ensure_can(actor, "employee.manage")
    record = Employee.objects.select_for_update().get(pk=record.pk)
    if "email" in data:
        data = {**data, "email": (data["email"] or "").strip().lower()}
    changes = apply_changes(record, data, EMPLOYEE_FIELDS)
    _check_employee_links(record, changed=changes)
    record.full_clean()
    if record.account is not None and "email" in changes and record.email:
        clash = User.objects.filter(email__iexact=record.email).exclude(pk=record.account.pk).exists()
        if clash:
            raise BusinessRuleError("Another login account already uses this email address.")
    record.save()
    _sync_account_from_record(record)
    if changes:
        log_activity(actor=actor, action=Action.UPDATE, entity=record, changes=changes, request=request)
    return record


@transaction.atomic
def change_employment_status(*, actor: User, record: Employee, status: str, request=None) -> Employee:
    """Change Active / On leave / Resigned / Terminated.

    Leavers lose access at once: their login account is deactivated in the same transaction (BR-23).
    The last active Administrator cannot be marked as having left.
    """
    ensure_can(actor, "employee.manage")
    record = Employee.objects.select_for_update().get(pk=record.pk)
    old = record.status
    if status == old:
        return record
    record.status = status
    record.full_clean()
    account = record.account
    if status in LEFT_STATUSES and account is not None:
        if account.pk == actor.pk:
            raise BusinessRuleError("You cannot mark yourself as having left.")
        if account.role == Role.ADMIN and account.is_active:
            _ensure_another_active_admin(account)
    record.save(update_fields=["status", "updated_at"])
    log_activity(actor=actor, action=Action.UPDATE, entity=record, changes={"status": [old, status]}, request=request)
    if status in LEFT_STATUSES and account is not None and account.is_active:
        User.objects.filter(pk=account.pk).update(is_active=False)
        log_activity(
            actor=actor,
            action=Action.DEACTIVATE,
            entity=account,
            changes={"is_active": ["True", "False"], "reason": ["", f"Employee {status.lower()}"]},
            request=request,
        )
    return record


# --- Approval policies -----------------------------------------------------------------------------


def approval_rule(document_type: str, value) -> tuple[bool, str]:
    """(approval needed?, approver role) for a document of this type and value.

    Uses the active policy for the document type, or DEFAULT_APPROVAL_RULES when there is none."""
    from decimal import Decimal

    from .models import DEFAULT_APPROVAL_RULES, ApprovalPolicy

    policy = ApprovalPolicy.objects.filter(document_type=document_type, is_active=True).first()
    if policy is not None:
        required, role, minimum = policy.requires_approval, policy.approver_role, policy.min_value
    else:
        required, role, minimum = DEFAULT_APPROVAL_RULES[document_type]
    return bool(required and Decimal(value) >= Decimal(minimum)), role


def ensure_can_approve(user, document_type: str, value, created_by_id) -> None:
    """Approvers: the policy's role or an Administrator; never the creator (Administrators exempt, D6)."""
    from django.core.exceptions import PermissionDenied

    _, role = approval_rule(document_type, value)
    if not (user.is_authenticated and user.is_active):
        raise PermissionDenied
    if user.role != Role.ADMIN and (user.role != role or created_by_id == user.pk):
        raise PermissionDenied
