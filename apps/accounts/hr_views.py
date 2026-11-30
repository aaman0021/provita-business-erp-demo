"""HR screens of the Administration module: directory, employee records, departments, designations, roles.

Every view checks its permission on the server (`require_permission` / `ensure_can`); templates only
hide buttons for convenience.
"""

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services
from .forms import (
    DepartmentForm,
    DesignationForm,
    DirectoryFilterForm,
    EmployeeRecordFilterForm,
    EmployeeRecordForm,
    EmploymentStatusForm,
)
from .models import WORKING_STATUSES, Department, Designation, Employee, Role, User
from .permissions import PERMISSIONS, can, require_permission

# --- Employee directory (everyone) ------------------------------------------------


@require_permission("employee.view_directory")
def directory(request):
    """Who is who: working employees with department, designation and work contacts. No HR details."""
    form = DirectoryFilterForm(request.GET or None)
    people = Employee.objects.filter(status__in=WORKING_STATUSES).select_related("department", "designation")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            people = people.filter(
                Q(full_name__icontains=q)
                | Q(employee_id__icontains=q)
                | Q(designation__title__icontains=q)
                | Q(department__name__icontains=q)
            )
        if form.cleaned_data["department"]:
            people = people.filter(department=form.cleaned_data["department"])
    page = paginate(request, people.order_by("full_name", "employee_id"))
    return render(request, "accounts/hr/directory.html", {"page": page, "filter_form": form})


# --- Employee records (HR Officer, Administrator) --------------------------------------


@require_permission("employee.view")
def hr_employee_list(request):
    form = EmployeeRecordFilterForm(request.GET or None)
    records = Employee.objects.select_related("department", "designation", "user_account")
    if form.is_valid():
        data = form.cleaned_data
        q = data["q"].strip()
        if q:
            records = records.filter(
                Q(full_name__icontains=q) | Q(employee_id__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q)
            )
        if data["department"]:
            records = records.filter(department=data["department"])
        if data["status"]:
            records = records.filter(status=data["status"])
        if data["account"] == "yes":
            records = records.filter(user_account__isnull=False)
        elif data["account"] == "no":
            records = records.filter(user_account__isnull=True)
    counts = dict(Employee.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    return render(
        request,
        "accounts/hr/employee_list.html",
        {
            "page": paginate(request, records),
            "filter_form": form,
            "total": sum(counts.values()),
            "working": sum(counts.get(s, 0) for s in WORKING_STATUSES),
            "can_manage": can(request.user, "employee.manage"),
        },
    )


@require_permission("employee.manage")
def hr_employee_create(request):
    form = EmployeeRecordForm(
        request.POST or None, initial=None if request.POST else {"employee_id": services.suggest_next_employee_id()}
    )
    if request.method == "POST" and form.is_valid():
        try:
            record = services.create_employee_record(actor=request.user, data=form.cleaned_data, request=request)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{record.employee_id} {record.full_name} added.")
            return redirect("accounts:hr_employee_detail", pk=record.pk)
    return render(request, "accounts/hr/employee_form.html", {"form": form, "is_new": True})


@require_permission("employee.view")
def hr_employee_detail(request, pk):
    record = get_object_or_404(
        Employee.objects.select_related("department", "designation", "reports_to", "user_account"), pk=pk
    )
    return render(
        request,
        "accounts/hr/employee_detail.html",
        {
            "record": record,
            "account": record.account,
            "direct_reports": record.direct_reports.order_by("full_name"),
            "status_form": EmploymentStatusForm(initial={"status": record.status}),
            "timeline": ActivityLog.objects.filter(entity_type="Employee", entity_id=str(record.pk)).order_by(
                "-created_at"
            )[:10],
            "can_manage": can(request.user, "employee.manage"),
            "can_create_account": can(request.user, "user.create") and record.account is None and not record.has_left,
        },
    )


@require_permission("employee.manage")
def hr_employee_update(request, pk):
    record = get_object_or_404(Employee, pk=pk)
    form = EmployeeRecordForm(request.POST or None, instance=record)
    if request.method == "POST" and form.is_valid():
        try:
            services.update_employee_record(actor=request.user, record=record, data=form.cleaned_data, request=request)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{record.employee_id} updated.")
            return redirect("accounts:hr_employee_detail", pk=record.pk)
    return render(request, "accounts/hr/employee_form.html", {"form": form, "record": record, "is_new": False})


@require_POST
@require_permission("employee.manage")
def hr_employee_status(request, pk):
    record = get_object_or_404(Employee, pk=pk)
    form = EmploymentStatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid employment status.")
        return redirect("accounts:hr_employee_detail", pk=record.pk)
    had_active_login = record.account is not None and record.account.is_active
    try:
        record = services.change_employment_status(
            actor=request.user, record=record, status=form.cleaned_data["status"], request=request
        )
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        text = f"{record.full_name} is now {record.get_status_display().lower()}."
        if record.has_left and had_active_login:
            text += " Their login account has been deactivated."
        messages.success(request, text)
    return redirect("accounts:hr_employee_detail", pk=record.pk)


# --- Departments and designations ------------------------------------------------------


@require_permission("employee.view")
def department_list(request):
    q = (request.GET.get("q") or "").strip()[:100]
    departments = Department.objects.select_related("parent").annotate(
        working=Count("employees", filter=Q(employees__status__in=WORKING_STATUSES))
    )
    if q:
        departments = departments.filter(Q(name__icontains=q) | Q(code__icontains=q))
    return render(
        request,
        "accounts/hr/department_list.html",
        {
            "page": paginate(request, departments.order_by("name")),
            "q": q,
            "can_manage": can(request.user, "org.manage"),
        },
    )


@require_permission("org.manage")
def department_create(request):
    return _department_form(request, None)


@require_permission("org.manage")
def department_update(request, pk):
    return _department_form(request, get_object_or_404(Department, pk=pk))


def _department_form(request, department):
    form = DepartmentForm(request.POST or None, instance=department)
    if request.method == "POST" and form.is_valid():
        try:
            if department is None:
                department = services.create_department(actor=request.user, data=form.cleaned_data, request=request)
            else:
                services.update_department(
                    actor=request.user, department=department, data=form.cleaned_data, request=request
                )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Department '{form.cleaned_data['name']}' saved.")
            return redirect("accounts:department_list")
    return render(
        request,
        "accounts/hr/org_form.html",
        {"form": form, "obj": department, "kind": "department", "list_url": "accounts:department_list"},
    )


@require_POST
@require_permission("org.manage")
def department_set_active(request, pk):
    department = get_object_or_404(Department, pk=pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_department_active(actor=request.user, department=department, active=active, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Department '{department}' {'reactivated' if active else 'deactivated'}.")
    return redirect("accounts:department_list")


@require_permission("employee.view")
def designation_list(request):
    q = (request.GET.get("q") or "").strip()[:100]
    designations = Designation.objects.annotate(
        working=Count("employees", filter=Q(employees__status__in=WORKING_STATUSES))
    )
    if q:
        designations = designations.filter(title__icontains=q)
    return render(
        request,
        "accounts/hr/designation_list.html",
        {
            "page": paginate(request, designations.order_by("title")),
            "q": q,
            "can_manage": can(request.user, "org.manage"),
        },
    )


@require_permission("org.manage")
def designation_create(request):
    return _designation_form(request, None)


@require_permission("org.manage")
def designation_update(request, pk):
    return _designation_form(request, get_object_or_404(Designation, pk=pk))


def _designation_form(request, designation):
    form = DesignationForm(request.POST or None, instance=designation)
    if request.method == "POST" and form.is_valid():
        try:
            if designation is None:
                services.create_designation(actor=request.user, data=form.cleaned_data, request=request)
            else:
                services.update_designation(
                    actor=request.user, designation=designation, data=form.cleaned_data, request=request
                )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Designation '{form.cleaned_data['title']}' saved.")
            return redirect("accounts:designation_list")
    return render(
        request,
        "accounts/hr/org_form.html",
        {"form": form, "obj": designation, "kind": "designation", "list_url": "accounts:designation_list"},
    )


@require_POST
@require_permission("org.manage")
def designation_set_active(request, pk):
    designation = get_object_or_404(Designation, pk=pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_designation_active(actor=request.user, designation=designation, active=active, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Designation '{designation}' {'reactivated' if active else 'deactivated'}.")
    return redirect("accounts:designation_list")


# --- Roles and permissions (read-only) -------------------------------------------------

# Readable group names for the permission codes' prefixes.
PERMISSION_GROUPS = {
    "account": "Own account",
    "user": "User accounts",
    "employee": "Employees",
    "org": "Departments & designations",
    "role": "Roles",
    "dashboard": "Dashboard",
    "finance": "Finance figures",
    "product": "Products",
    "category": "Categories",
    "supplier": "Suppliers",
    "stock": "Inventory",
    "purchase": "Purchase orders",
    "requisition": "Store requisitions",
    "report": "Reports",
    "audit": "Activity log",
    "warehouse": "Warehouses",
    "approval_policy": "Approval policies",
    "master": "Master data",
    "accounting": "Accounting",
    "sales": "Sales",
    "distribution": "Distribution",
    "transport": "Transportation",
    "support": "IT Support",
}


def _role_rows():
    users_per_role = dict(
        User.objects.filter(is_active=True).values_list("role").annotate(n=Count("id")).values_list("role", "n")
    )
    return [
        {
            "code": r.value,
            "label": r.label,
            "users": users_per_role.get(r.value, 0),
            "count": sum(1 for allowed in PERMISSIONS.values() if r in allowed),
        }
        for r in Role
    ]


@require_permission("role.view")
def role_list(request):
    """Roles: how many people have each one, and who they are."""
    people = User.objects.select_related("employee_record__department").order_by("role", "employee_id")
    by_role = {r.value: [] for r in Role}
    for user in people:
        by_role.setdefault(user.role, []).append(user)
    roles = _role_rows()
    for row in roles:
        row["people"] = by_role.get(row["code"], [])
    return render(request, "accounts/hr/role_list.html", {"roles": roles})


@require_permission("role.view")
def permission_list(request):
    """The permission matrix exactly as the server enforces it (apps/accounts/permissions.py)."""
    roles = list(Role)
    groups: dict[str, list] = {}
    for action, allowed in PERMISSIONS.items():
        prefix = action.split(".", 1)[0]
        groups.setdefault(PERMISSION_GROUPS.get(prefix, prefix.replace("_", " ").title()), []).append(
            {"code": action, "allowed": [role in allowed for role in roles]}
        )
    return render(request, "accounts/hr/permission_list.html", {"roles": _role_rows(), "groups": groups})
