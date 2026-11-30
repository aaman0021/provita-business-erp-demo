"""Suppliers (doc 02 §3.4). Suppliers are deactivated, never deleted."""

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

supplier_code_validator = RegexValidator(
    r"^[A-Z0-9][A-Z0-9-]{1,19}$",
    "Supplier code must be 2–20 characters: letters, digits and '-' only.",
)
phone_validator = RegexValidator(
    r"^[0-9+()\- ]{6,30}$",
    "Phone number may contain only digits, spaces and + - ( ), 6–30 characters.",
)


class Supplier(models.Model):
    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[supplier_code_validator],
        error_messages={"unique": "A supplier with this code already exists."},
    )
    name = models.CharField(max_length=200)
    contact_person = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True, validators=[phone_validator])
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="suppliers_supplier_name_unique_ci",
                violation_error_message="A supplier with this name already exists.",
            ),
        ]

    def __str__(self):
        return f"{self.code} – {self.name}"

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)
