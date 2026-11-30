from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.hashers import make_password
from django.db.models import Q

from apps.core.forms import BootstrapFormMixin  # noqa: F401  (re-exported)

from . import services
from .models import (
    WORKING_STATUSES,
    Department,
    Designation,
    Employee,
    EmploymentStatus,
    Role,
    User,
    normalize_employee_id,
)

GENERIC_LOGIN_ERROR = "Invalid Employee ID or password, or the account is temporarily locked."


class EmployeeLoginForm(BootstrapFormMixin, AuthenticationForm):
    """Login with Employee ID + password, with lockout after repeated failures (FR-AUTH-03).

    The same generic message is shown for every failure so the form does not reveal
    whether an Employee ID exists, is inactive or is locked (SEC-06).
    """

    username = forms.CharField(
        label="Employee ID",
        max_length=20,
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username", "placeholder": "e.g. PG-0001"}),
    )
    error_messages = {"invalid_login": GENERIC_LOGIN_ERROR, "inactive": GENERIC_LOGIN_ERROR}

    def clean(self):
        employee_id = normalize_employee_id(self.cleaned_data.get("username"))
        password = self.cleaned_data.get("password")
        if not employee_id or not password:
            return self.cleaned_data

        user = User.objects.filter(employee_id=employee_id).first()
        if user is not None:
            services.clear_expired_lock(user)
            if user.is_locked():
                make_password(password)  # keep response time similar to a normal attempt
                services.register_failed_login(employee_id, self.request)
                raise forms.ValidationError(GENERIC_LOGIN_ERROR, code="invalid_login")

        self.user_cache = authenticate(self.request, username=employee_id, password=password)
        if self.user_cache is None:
            services.register_failed_login(employee_id, self.request)
            raise forms.ValidationError(GENERIC_LOGIN_ERROR, code="invalid_login")
        self.confirm_login_allowed(self.user_cache)
        services.register_successful_login(self.user_cache)
        return self.cleaned_data


class OwnPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    pass


def _default_password_help() -> str:
    return (
        f"Leave both password boxes empty to use the default password ({settings.DEFAULT_EMPLOYEE_PASSWORD}). "
        f"Otherwise at least {settings.PASSWORD_MIN_LENGTH} characters."
    )


def _resolve_password(form, field1: str, field2: str, user) -> None:
    """Shared password logic: both empty -> default password; otherwise they must match and pass validation.

    The chosen password is stored in form.cleaned_data["password"].
    """
    p1, p2 = form.cleaned_data.get(field1, ""), form.cleaned_data.get(field2, "")
    if not p1 and not p2:
        form.cleaned_data["password"] = settings.DEFAULT_EMPLOYEE_PASSWORD
        return
    if p1 != p2:
        form.add_error(field2, "The two passwords do not match.")
        return
    try:
        password_validation.validate_password(p1, user)
    except forms.ValidationError as exc:
        form.add_error(field1, exc)
        return
    form.cleaned_data["password"] = p1


class EmployeeCreateForm(BootstrapFormMixin, forms.ModelForm):
    password1 = forms.CharField(
        label="Password",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        # Explicit field list: no is_staff / is_superuser / lock fields can be posted (SEC-03).
        fields = ["employee_id", "full_name", "role", "email"]

    def clean_employee_id(self):
        # Normalise before the model's unique check runs, so "pg-0001" clashes with "PG-0001".
        return normalize_employee_id(self.cleaned_data.get("employee_id"))

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = _default_password_help()

    def clean(self):
        cleaned = super().clean()
        candidate = User(employee_id=cleaned.get("employee_id", ""), full_name=cleaned.get("full_name", ""))
        _resolve_password(self, "password1", "password2", candidate)
        return cleaned


class EmployeeUpdateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "role", "email"]

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        # The role select is disabled for the admin's own account (they cannot change their own role).
        if actor is not None and self.instance.pk == actor.pk:
            self.fields["role"].disabled = True
            self.fields["role"].help_text = "You cannot change your own role."

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()


class PasswordResetByAdminForm(BootstrapFormMixin, forms.Form):
    new_password1 = forms.CharField(label="New password", required=False, widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="Confirm new password", required=False, widget=forms.PasswordInput)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].help_text = _default_password_help()

    def clean(self):
        cleaned = super().clean()
        _resolve_password(self, "new_password1", "new_password2", self.user)
        return cleaned


class EmployeeFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search", max_length=100)
    role = forms.ChoiceField(required=False, choices=[("", "All roles"), *Role.choices])
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses"), ("active", "Active"), ("inactive", "Inactive")]
    )


# --- HR records (Phase 2) -----------------------------------------------------------


class DepartmentForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = ["code", "name", "parent", "description"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        parents = Department.objects.filter(is_active=True)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents
        self.fields["parent"].empty_label = "— None (top level) —"

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip().upper()


class DesignationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Designation
        fields = ["title", "description"]


class EmployeeRecordForm(BootstrapFormMixin, forms.ModelForm):
    """HR details. The Employee ID can be set only when the record is created."""

    class Meta:
        model = Employee
        fields = [
            "employee_id",
            "full_name",
            "department",
            "designation",
            "reports_to",
            "email",
            "phone",
            "joining_date",
        ]
        widgets = {"joining_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
        labels = {"reports_to": "Reports to"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(is_active=True)
        self.fields["designation"].queryset = Designation.objects.filter(is_active=True)
        managers = Employee.objects.filter(status__in=WORKING_STATUSES)
        if self.instance.pk:
            del self.fields["employee_id"]
            managers = managers.exclude(pk=self.instance.pk)
            # Keep a current link selectable even if it was deactivated since.
            for name, model in (("department", Department), ("designation", Designation)):
                current = getattr(self.instance, f"{name}_id")
                if current:
                    self.fields[name].queryset = model.objects.filter(Q(is_active=True) | Q(pk=current))
        self.fields["reports_to"].queryset = managers
        self.fields["department"].empty_label = "— Not set —"
        self.fields["designation"].empty_label = "— Not set —"
        self.fields["reports_to"].empty_label = "— Nobody —"

    def clean_employee_id(self):
        return normalize_employee_id(self.cleaned_data.get("employee_id"))

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()


class EmploymentStatusForm(BootstrapFormMixin, forms.Form):
    status = forms.ChoiceField(label="Employment status", choices=EmploymentStatus.choices)


class EmployeeRecordFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search", max_length=100)
    department = forms.ModelChoiceField(
        required=False, queryset=Department.objects.all(), empty_label="All departments"
    )
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *EmploymentStatus.choices])
    account = forms.ChoiceField(
        required=False,
        label="Login",
        choices=[("", "With or without login"), ("yes", "Has a login"), ("no", "No login")],
    )


class DirectoryFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search", max_length=100)
    department = forms.ModelChoiceField(
        required=False, queryset=Department.objects.filter(is_active=True), empty_label="All departments"
    )
