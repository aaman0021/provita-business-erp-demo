from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services
from .forms import (
    EmployeeCreateForm,
    EmployeeFilterForm,
    EmployeeLoginForm,
    EmployeeUpdateForm,
    OwnPasswordChangeForm,
    PasswordResetByAdminForm,
)
from .models import Employee, User
from .permissions import can, require_permission

# --- Login / logout / own password ------------------------------------------------


class EmployeeLoginView(LoginView):
    form_class = EmployeeLoginForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class EmployeeLogoutView(LogoutView):
    """POST-only logout (Django default), so a link on another site cannot log users out."""


class OwnPasswordChangeView(PasswordChangeView):
    form_class = OwnPasswordChangeForm
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("core:dashboard")

    def form_valid(self, form):
        response = super().form_valid(form)  # saves and keeps the session valid
        services.complete_own_password_change(user=self.request.user, request=self.request)
        messages.success(self.request, "Your password has been changed.")
        return response


@require_permission("account.self")
def profile(request):
    return render(request, "accounts/profile.html", {"employee": request.user})


# --- Employee management (Administrator) -----------------------------------------


@require_permission("user.view")
def employee_list(request):
    form = EmployeeFilterForm(request.GET or None)
    employees = User.objects.select_related("employee_record__department")
    if form.is_valid():
        q = form.cleaned_data["q"].strip()
        if q:
            employees = employees.filter(
                Q(employee_id__icontains=q)
                | Q(full_name__icontains=q)
                | Q(email__icontains=q)
                | Q(employee_record__department__name__icontains=q)
            )
        if form.cleaned_data["role"]:
            employees = employees.filter(role=form.cleaned_data["role"])
        if form.cleaned_data["status"] == "active":
            employees = employees.filter(is_active=True)
        elif form.cleaned_data["status"] == "inactive":
            employees = employees.filter(is_active=False)
    page = paginate(request, employees)
    return render(request, "accounts/employee_list.html", {"page": page, "filter_form": form})


@require_permission("user.create")
def employee_create(request):
    if request.method == "POST":
        form = EmployeeCreateForm(request.POST)
        if form.is_valid():
            data = {k: v for k, v in form.cleaned_data.items() if k not in ("password", "password1", "password2")}
            try:
                employee = services.create_employee(
                    actor=request.user, password=form.cleaned_data["password"], request=request, **data
                )
            except BusinessRuleError as exc:
                messages.error(request, str(exc))
                return render(request, "accounts/employee_form.html", {"form": form, "is_new": True})
            messages.success(
                request,
                f"Employee {employee.employee_id} created. They can now log in with their Employee ID "
                "and the password you set.",
            )
            return redirect("accounts:employee_detail", pk=employee.pk)
    else:
        initial = {"employee_id": services.suggest_next_employee_id()}
        record = None
        if (record_pk := request.GET.get("employee", "")).isdigit():
            # "Create login" from an HR record: start from that employee's details.
            record = Employee.objects.filter(pk=record_pk, user_account__isnull=True).first()
            if record is not None:
                initial = {"employee_id": record.employee_id, "full_name": record.full_name, "email": record.email}
        form = EmployeeCreateForm(initial=initial)
    return render(request, "accounts/employee_form.html", {"form": form, "is_new": True})


@require_permission("user.view")
def employee_detail(request, pk):
    employee = get_object_or_404(User, pk=pk)
    recent_activity = ActivityLog.objects.filter(entity_type="User", entity_id=str(employee.pk))[:10]
    return render(
        request,
        "accounts/employee_detail.html",
        {
            "employee": employee,
            "recent_activity": recent_activity,
            "can_change_status": can(request.user, "user.deactivate", employee),
        },
    )


@require_permission("user.update")
def employee_update(request, pk):
    employee = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = EmployeeUpdateForm(request.POST, instance=employee, actor=request.user)
        if form.is_valid():
            try:
                services.update_employee(actor=request.user, user=employee, data=form.cleaned_data, request=request)
            except BusinessRuleError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, f"Employee {employee.employee_id} updated.")
                return redirect("accounts:employee_detail", pk=employee.pk)
    else:
        form = EmployeeUpdateForm(instance=employee, actor=request.user)
    return render(request, "accounts/employee_form.html", {"form": form, "employee": employee, "is_new": False})


@require_POST
@require_permission("user.deactivate")
def employee_set_active(request, pk):
    employee = get_object_or_404(User, pk=pk)
    activate = request.POST.get("active") == "1"
    try:
        services.set_employee_active(actor=request.user, user=employee, active=activate, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        state = "reactivated" if activate else "deactivated"
        messages.success(request, f"Employee {employee.employee_id} {state}.")
    return redirect("accounts:employee_detail", pk=employee.pk)


@require_permission("user.reset_password")
def employee_reset_password(request, pk):
    employee = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = PasswordResetByAdminForm(request.POST, user=employee)
        if form.is_valid():
            services.reset_employee_password(
                actor=request.user,
                user=employee,
                new_password=form.cleaned_data["password"],
                request=request,
            )
            if employee.pk == request.user.pk:
                employee.refresh_from_db()
                update_session_auth_hash(request, employee)
            messages.success(
                request,
                f"New password set for {employee.employee_id}. The account is unlocked.",
            )
            return redirect("accounts:employee_detail", pk=employee.pk)
    else:
        form = PasswordResetByAdminForm(user=employee)
    return render(request, "accounts/employee_reset_password.html", {"form": form, "employee": employee})
