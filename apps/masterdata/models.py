"""Shared master data of the Master module (owner's structure, 2026-11-15): banks, terms & conditions
and sales people. Records are deactivated, never deleted."""

from decimal import Decimal

from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

CODE = RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")


class Bank(models.Model):
    """A bank branch the company deals with (company accounts, supplier and customer payments)."""

    code = models.CharField(
        max_length=20, unique=True, validators=[CODE], error_messages={"unique": "Another bank already uses this code."}
    )
    name = models.CharField("Bank name", max_length=150)
    branch = models.CharField(max_length=150)
    routing_number = models.CharField(
        max_length=9,
        blank=True,
        validators=[RegexValidator(r"^\d{9}$", "A routing number has exactly 9 digits.")],
    )
    swift_code = models.CharField(
        "SWIFT code",
        max_length=11,
        blank=True,
        validators=[RegexValidator(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$", "A SWIFT code has 8 or 11 letters/digits.")],
    )
    address = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "branch"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                Lower("branch"),
                name="masterdata_bank_branch_unique_ci",
                violation_error_message="This branch of this bank is already registered.",
            ),
        ]

    def __str__(self):
        return f"{self.name} — {self.branch}"

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.swift_code = (self.swift_code or "").strip().upper()
        super().save(*args, **kwargs)


class TermsUse(models.TextChoices):
    PURCHASE = "PURCHASE", "Purchase documents"
    SALES = "SALES", "Sales documents"
    BOTH = "BOTH", "Purchase and sales"


class TermsAndConditions(models.Model):
    """Reusable terms printed on purchase orders and sales documents."""

    title = models.CharField(max_length=150)
    applies_to = models.CharField(max_length=10, choices=TermsUse.choices, default=TermsUse.BOTH)
    body = models.TextField("Text")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]
        verbose_name = "terms & conditions"
        verbose_name_plural = "terms & conditions"
        constraints = [
            models.UniqueConstraint(
                Lower("title"),
                name="masterdata_terms_title_unique_ci",
                violation_error_message="Terms with this title already exist.",
            ),
            models.CheckConstraint(condition=Q(applies_to__in=TermsUse.values), name="masterdata_terms_use_valid"),
        ]

    def __str__(self):
        return self.title


class SalesPerson(models.Model):
    """A sales officer: an employee with a territory and an optional monthly target."""

    employee = models.OneToOneField(
        "accounts.Employee",
        on_delete=models.PROTECT,
        related_name="sales_person",
        error_messages={"unique": "This employee is already a sales person."},
    )
    territory = models.CharField(max_length=100, help_text="Area covered, e.g. Bogura district")
    monthly_target = models.DecimalField(
        "Monthly target (৳)",
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee__full_name"]
        verbose_name_plural = "sales people"
        constraints = [
            models.CheckConstraint(condition=Q(monthly_target__gte=0), name="masterdata_salesperson_target_gte_0"),
        ]

    def __str__(self):
        return f"{self.employee.full_name} ({self.territory})"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.employee_id and self.employee.has_left:
            raise ValidationError({"employee": "This person has left the company."})
