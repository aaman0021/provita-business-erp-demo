"""Transportation (week 3): vehicle types, vehicles with their documents, drivers and helpers, the
transport schedule, transport expenses and the rent of hired vehicles. Rules live in services.py."""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

MONEY = {"max_digits": 14, "decimal_places": 2}
EXPIRY_WARNING_DAYS = 30
CODE = RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")


class VehicleType(models.Model):
    code = models.CharField(max_length=20, unique=True, validators=[CODE])
    name = models.CharField(max_length=100)
    capacity_kg = models.PositiveIntegerField("Typical capacity (kg)", default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Ownership(models.TextChoices):
    OWNED = "OWNED", "Company owned"
    RENTED = "RENTED", "Rented / hired"


DOCUMENTS = (
    ("fitness_expiry", "Fitness certificate"),
    ("tax_token_expiry", "Tax token"),
    ("insurance_expiry", "Insurance"),
    ("route_permit_expiry", "Route permit"),
)


class Vehicle(models.Model):
    """A registered vehicle (Transport registration) with the expiry dates of its papers."""

    registration_no = models.CharField(
        "Registration no.",
        max_length=30,
        unique=True,
        error_messages={"unique": "Another vehicle already has this registration number."},
    )
    vehicle_type = models.ForeignKey(VehicleType, on_delete=models.PROTECT, related_name="vehicles")
    ownership = models.CharField(max_length=10, choices=Ownership.choices, default=Ownership.OWNED)
    owner_name = models.CharField("Owner (hired vehicles)", max_length=150, blank=True)
    capacity_kg = models.PositiveIntegerField("Capacity (kg)", validators=[MinValueValidator(1)])
    fitness_expiry = models.DateField("Fitness valid until")
    tax_token_expiry = models.DateField("Tax token valid until")
    insurance_expiry = models.DateField("Insurance valid until")
    route_permit_expiry = models.DateField("Route permit valid until")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["registration_no"]

    def __str__(self):
        return self.registration_no

    def clean(self):
        if self.ownership == Ownership.RENTED and not self.owner_name.strip():
            raise ValidationError({"owner_name": "Give the owner of a hired vehicle."})

    def expired_documents(self, on=None) -> list[str]:
        """Papers that are not valid on `on` (default today)."""
        on = on or timezone.localdate()
        return [label for field, label in DOCUMENTS if getattr(self, field) < on]

    def expiring_documents(self, days=EXPIRY_WARNING_DAYS) -> list[tuple[str, object]]:
        today = timezone.localdate()
        limit = today + timedelta(days=days)
        return [(label, getattr(self, field)) for field, label in DOCUMENTS if getattr(self, field) <= limit]

    @property
    def next_expiry(self):
        return min(getattr(self, field) for field, _ in DOCUMENTS)


class CrewRole(models.TextChoices):
    DRIVER = "DRIVER", "Driver"
    HELPER = "HELPER", "Helper"


class TransportEmployee(models.Model):
    """A driver or helper — always an employee record (HRM). Drivers need a valid licence."""

    employee = models.OneToOneField(
        "accounts.Employee",
        on_delete=models.PROTECT,
        related_name="transport_profile",
        error_messages={"unique": "This employee is already in the transport crew."},
    )
    crew_role = models.CharField("Role", max_length=10, choices=CrewRole.choices, default=CrewRole.DRIVER)
    licence_no = models.CharField("Driving licence no.", max_length=30, blank=True)
    licence_expiry = models.DateField("Licence valid until", null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee__full_name"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(crew_role="DRIVER") | (~Q(licence_no="") & Q(licence_expiry__isnull=False)),
                name="transport_driver_has_licence",
                violation_error_message="A driver needs a licence number and its expiry date.",
            )
        ]

    def __str__(self):
        return f"{self.employee.full_name} ({self.get_crew_role_display().lower()})"

    def clean(self):
        if self.crew_role == CrewRole.DRIVER and (not self.licence_no.strip() or not self.licence_expiry):
            raise ValidationError("A driver needs a licence number and its expiry date.")

    def licence_valid(self, on=None) -> bool:
        if self.crew_role != CrewRole.DRIVER:
            return True
        return bool(self.licence_expiry and self.licence_expiry >= (on or timezone.localdate()))


class ScheduleStatus(models.TextChoices):
    PLANNED = "PLANNED", "Planned"
    CANCELLED = "CANCELLED", "Cancelled"


class TransportSchedule(models.Model):
    """A vehicle and driver booked for some days (other than distribution trips, e.g. a supplier pick-up
    or maintenance). Nobody and nothing is booked twice at the same time."""

    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="schedules")
    driver = models.ForeignKey(
        TransportEmployee, null=True, blank=True, on_delete=models.PROTECT, related_name="schedules"
    )
    start_date = models.DateField()
    end_date = models.DateField()
    purpose = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=ScheduleStatus.choices, default=ScheduleStatus.PLANNED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_date", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=F("start_date")), name="transport_schedule_dates_in_order")
        ]

    def __str__(self):
        return f"{self.vehicle} {self.start_date:%d %b}–{self.end_date:%d %b}: {self.purpose}"


class ExpenseCategory(models.TextChoices):
    FUEL = "FUEL", "Fuel"
    TOLL = "TOLL", "Toll / ferry"
    REPAIR = "REPAIR", "Repair / maintenance"
    PAPERS = "PAPERS", "Papers renewal"
    OTHER = "OTHER", "Other"


class TransportExpense(models.Model):
    """A cost for one vehicle (TE-…), paid from a bank or cash account and posted at once:
    Dr Transport costs / Cr the bank or cash account."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="expenses")
    expense_date = models.DateField()
    category = models.CharField(max_length=10, choices=ExpenseCategory.choices)
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    paid_from = models.ForeignKey("accounting.Account", on_delete=models.PROTECT, related_name="+")
    reference = models.CharField("Receipt / memo no.", max_length=50, blank=True)
    note = models.CharField(max_length=255, blank=True)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-expense_date", "-id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="transport_expense_amount_gt_0")]

    def __str__(self):
        return self.number or f"TE #{self.pk}"


class TransportRent(models.Model):
    """Rent for a hired vehicle for a period (TR-…). Posted at once: Dr Vehicle rent / Cr bank or cash.
    Periods of one vehicle never overlap, so nothing is paid twice."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="rents")
    period_from = models.DateField()
    period_to = models.DateField()
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    paid_from = models.ForeignKey("accounting.Account", on_delete=models.PROTECT, related_name="+")
    payment_date = models.DateField()
    reference = models.CharField("Cheque / transfer ref.", max_length=50, blank=True)
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_from", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="transport_rent_amount_gt_0"),
            models.CheckConstraint(condition=Q(period_to__gte=F("period_from")), name="transport_rent_period_in_order"),
        ]

    def __str__(self):
        return self.number or f"TR #{self.pk}"
