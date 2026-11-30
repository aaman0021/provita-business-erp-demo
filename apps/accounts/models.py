"""Administration data: HR records (departments, designations, employees) and login accounts.

* `Employee` is the HR record of a person. Not everyone has a login (e.g. drivers, labourers).
* `User` is the login account *of* an employee; employees log in with their Employee ID.
  `User.employee_id` must equal `User.employee_record.employee_id` (enforced in services.py).
"""

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

EMPLOYEE_ID_PATTERN = r"^[A-Z0-9][A-Z0-9-]{2,19}$"

employee_id_validator = RegexValidator(
    EMPLOYEE_ID_PATTERN,
    "Employee ID must be 3–20 characters: letters, digits and '-' only, starting with a letter or digit.",
)


def normalize_employee_id(value: str | None) -> str:
    """Employee IDs are case-insensitive: trim spaces and store/compare in upper case."""
    return (value or "").strip().upper()


class Role(models.TextChoices):
    ADMIN = "ADMIN", "Administrator"
    MANAGER = "MANAGER", "Manager"
    STAFF = "STAFF", "Inventory Staff"
    HR_OFFICER = "HR_OFFICER", "HR Officer"
    EMPLOYEE = "EMPLOYEE", "General Employee"


# --- HR records ------------------------------------------------------------------------


class Department(models.Model):
    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")],
        help_text="Short code, e.g. WH for Warehouse.",
        error_messages={"unique": "Another department already uses this code."},
    )
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        help_text="The department this one belongs to (optional).",
    )
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="accounts_department_name_unique_ci",
                violation_error_message="Another department already has this name.",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    def clean(self):
        # The parent chain must not loop back to this department (e.g. A -> B -> A).
        seen = {self.pk} if self.pk else set()
        node = self.parent
        while node is not None:
            if node.pk in seen:
                raise ValidationError(
                    {"parent": "A department cannot be placed under itself or one of its sub-departments."}
                )
            seen.add(node.pk)
            node = node.parent


class Designation(models.Model):
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(
                Lower("title"),
                name="accounts_designation_title_unique_ci",
                violation_error_message="Another designation already has this title.",
            ),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        self.title = (self.title or "").strip()
        super().save(*args, **kwargs)


class EmploymentStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    ON_LEAVE = "ON_LEAVE", "On leave"
    RESIGNED = "RESIGNED", "Resigned"
    TERMINATED = "TERMINATED", "Terminated"


# Leavers: their login account is deactivated and cannot be reactivated (BR-23).
LEFT_STATUSES = frozenset({EmploymentStatus.RESIGNED, EmploymentStatus.TERMINATED})
# Listed in the employee directory.
WORKING_STATUSES = frozenset({EmploymentStatus.ACTIVE, EmploymentStatus.ON_LEAVE})


class Employee(models.Model):
    """The HR record of a person. Never deleted: people leave (status), the record stays for the audit trail."""

    employee_id = models.CharField(
        "Employee ID",
        max_length=20,
        unique=True,
        validators=[employee_id_validator],
        error_messages={"unique": "An employee with this Employee ID already exists."},
    )
    full_name = models.CharField(max_length=150)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT, related_name="employees"
    )
    designation = models.ForeignKey(
        Designation, null=True, blank=True, on_delete=models.PROTECT, related_name="employees"
    )
    reports_to = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="direct_reports"
    )
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    joining_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=EmploymentStatus.choices, default=EmploymentStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee_id"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                condition=~Q(email=""),
                name="accounts_employee_email_unique_ci",
                violation_error_message="Another employee already uses this email address.",
            ),
            models.CheckConstraint(
                condition=Q(status__in=EmploymentStatus.values), name="accounts_employee_status_valid"
            ),
        ]

    def __str__(self):
        return f"{self.employee_id} – {self.full_name}"

    def save(self, *args, **kwargs):
        self.employee_id = normalize_employee_id(self.employee_id)
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def clean(self):
        seen = {self.pk} if self.pk else set()
        node = self.reports_to
        while node is not None:
            if node.pk in seen:
                raise ValidationError(
                    {"reports_to": "An employee cannot report to themselves, directly or indirectly."}
                )
            seen.add(node.pk)
            node = node.reports_to

    @property
    def has_left(self) -> bool:
        return self.status in LEFT_STATUSES

    @property
    def account(self):
        """The login account, or None."""
        try:
            return self.user_account
        except ObjectDoesNotExist:
            return None


class UserManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, employee_id):
        # Lets employees type their ID in any letter case on the login page.
        return self.get(employee_id=normalize_employee_id(employee_id))

    def create_user(self, employee_id, password=None, **extra_fields):
        if not employee_id:
            raise ValueError("Employee ID is required")
        extra_fields.setdefault("role", Role.STAFF)
        user = self.model(employee_id=normalize_employee_id(employee_id), **extra_fields)
        user.set_password(password)
        # Validate the account first, so bad input is reported as a validation error, not a database error.
        user.full_clean(exclude=["password", "employee_record"])
        if user.employee_record_id is None:
            # Every login belongs to an HR record with the same Employee ID (create a basic one if needed).
            user.employee_record, _ = Employee.objects.get_or_create(
                employee_id=user.employee_id, defaults={"full_name": user.full_name, "email": user.email}
            )
        user.save(using=self._db)
        return user

    def create_superuser(self, employee_id, password=None, **extra_fields):
        """Used by `manage.py createsuperuser` to create the first Administrator."""
        extra_fields.update(role=Role.ADMIN, is_staff=True, is_superuser=True)
        extra_fields.setdefault("full_name", "System Administrator")
        return self.create_user(employee_id, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    employee_id = models.CharField(
        "Employee ID",
        max_length=20,
        unique=True,
        validators=[employee_id_validator],
        help_text="Used to log in. Cannot be changed after the account is created.",
        error_messages={"unique": "An employee with this Employee ID already exists."},
    )
    full_name = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STAFF)
    # The HR record this login belongs to. Named employee_record because `employee_id` is the login field.
    employee_record = models.OneToOneField(
        Employee, null=True, blank=True, on_delete=models.PROTECT, related_name="user_account"
    )

    is_active = models.BooleanField(default=True)
    # is_staff / is_superuser only control access to Django's developer admin site;
    # they are NOT business roles.
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    failed_login_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    must_change_password = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "employee_id"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["employee_id"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                condition=~Q(email=""),
                name="accounts_user_email_unique_ci",
                violation_error_message="Another employee already uses this email address.",
            ),
            models.CheckConstraint(condition=Q(role__in=Role.values), name="accounts_user_role_valid"),
        ]

    def __str__(self):
        return f"{self.employee_id} – {self.full_name}"

    def save(self, *args, **kwargs):
        self.employee_id = normalize_employee_id(self.employee_id)
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    # --- Convenience helpers ------------------------------------------------
    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def is_manager(self) -> bool:
        return self.role == Role.MANAGER

    # Department and designation live on the HR record (moved from free text in Phase 2).
    @property
    def department(self):
        return self.employee_record.department if self.employee_record_id else None

    @property
    def designation(self):
        return self.employee_record.designation if self.employee_record_id else None

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name.split(" ")[0] if self.full_name else self.employee_id

    def is_locked(self, now=None) -> bool:
        now = now or timezone.now()
        return bool(self.locked_until and self.locked_until > now)

    @staticmethod
    def lockout_settings():
        return settings.LOGIN_MAX_FAILED_ATTEMPTS, settings.LOGIN_LOCKOUT_MINUTES


# --- Approval policies (owner's structure, Administration → Approval Policies) -----------------------


class ApprovalDocument(models.TextChoices):
    """Documents whose approval is configurable. More are added as their modules are built."""

    STOCK_DAMAGE = "STOCK_DAMAGE", "Stock damage"
    STOCK_TRANSFER = "STOCK_TRANSFER", "Stock transfer and putaway"


# Used when no active policy exists for a document (e.g. a fresh installation).
# document -> (requires approval, approver role, from value ৳)
DEFAULT_APPROVAL_RULES = {
    ApprovalDocument.STOCK_DAMAGE: (True, Role.MANAGER, 0),
    ApprovalDocument.STOCK_TRANSFER: (False, Role.MANAGER, 0),
}


class ApprovalPolicy(models.Model):
    """Who must approve a document, and from which value. One policy per document type.

    Approvers are the chosen role or an Administrator, and never the person who created the document
    (Administrators exempt, as for purchase orders — D6)."""

    document_type = models.CharField(
        max_length=30,
        choices=ApprovalDocument.choices,
        unique=True,
        error_messages={"unique": "This document already has a policy. Edit that one."},
    )
    requires_approval = models.BooleanField(default=True)
    approver_role = models.CharField(max_length=20, choices=Role.choices, default=Role.MANAGER)
    min_value = models.DecimalField(
        "Needs approval from (৳)",
        max_digits=14,
        decimal_places=2,
        default=0,
        help_text="0 = every document. Otherwise only documents worth at least this much.",
    )
    note = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["document_type"]
        verbose_name_plural = "approval policies"
        constraints = [
            models.CheckConstraint(condition=Q(min_value__gte=0), name="accounts_policy_min_value_gte_0"),
            models.CheckConstraint(
                condition=Q(document_type__in=ApprovalDocument.values), name="accounts_policy_document_valid"
            ),
        ]

    def __str__(self):
        return self.get_document_type_display()
