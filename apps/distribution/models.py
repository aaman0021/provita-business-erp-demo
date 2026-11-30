"""Distribution (week 3): trips that carry dispatched delivery orders on one vehicle along a route, and
the trip bill. Vehicles and crew come from Transportation; delivery orders from Sales."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class TripStatus(models.TextChoices):
    PLANNED = "PLANNED", "Planned"  # deliveries grouped, no vehicle yet
    ASSIGNED = "ASSIGNED", "Vehicle assigned"
    DISPATCHED = "IN_TRANSIT", "On the road"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"


ACTIVE_TRIP_STATUSES = (TripStatus.PLANNED, TripStatus.ASSIGNED, TripStatus.DISPATCHED)


class Trip(models.Model):
    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    trip_date = models.DateField()
    route = models.CharField(max_length=200, help_text="e.g. Bogura → Sherpur → Dhunat")
    vehicle = models.ForeignKey(
        "transport.Vehicle", null=True, blank=True, on_delete=models.PROTECT, related_name="trips"
    )
    driver = models.ForeignKey(
        "transport.TransportEmployee", null=True, blank=True, on_delete=models.PROTECT, related_name="driven_trips"
    )
    helper = models.ForeignKey(
        "transport.TransportEmployee", null=True, blank=True, on_delete=models.PROTECT, related_name="helped_trips"
    )
    status = models.CharField(max_length=12, choices=TripStatus.choices, default=TripStatus.PLANNED)
    distance_km = models.PositiveIntegerField("Distance (km)", null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-trip_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status="PLANNED")
                | Q(status="CANCELLED")
                | (Q(vehicle__isnull=False) & Q(driver__isnull=False)),
                name="distribution_trip_vehicle_once_assigned",
            ),
            models.CheckConstraint(
                condition=Q(helper__isnull=True) | ~Q(helper=models.F("driver")),
                name="distribution_trip_helper_not_driver",
            ),
        ]

    def __str__(self):
        return self.number or f"Trip #{self.pk}"


class TripStop(models.Model):
    """One delivery order carried on a trip. A delivery order is on at most one active trip."""

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="stops")
    delivery = models.ForeignKey("sales.DeliveryOrder", on_delete=models.PROTECT, related_name="trip_stops")
    sequence = models.PositiveIntegerField(default=1)
    delivered = models.BooleanField(null=True, blank=True)  # None = not known yet; False = brought back
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["sequence", "id"]
        constraints = [models.UniqueConstraint(fields=["trip", "delivery"], name="distribution_stop_once_per_trip")]

    def __str__(self):
        return f"{self.trip} → {self.delivery}"


class TripBill(models.Model):
    """The cost of a completed trip (TB-…): distance × rate + other charges, paid from a bank or cash
    account and posted at once: Dr Transport costs / Cr the bank or cash account."""

    number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    trip = models.OneToOneField(Trip, on_delete=models.PROTECT, related_name="bill")
    bill_date = models.DateField()
    distance_km = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    rate_per_km = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    other_charges = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    paid_from = models.ForeignKey("accounting.Account", on_delete=models.PROTECT, related_name="+")
    voucher = models.OneToOneField(
        "accounting.Voucher", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-bill_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0) & Q(other_charges__gte=0), name="distribution_bill_amounts_valid"
            ),
        ]

    def __str__(self):
        return self.number or f"TB #{self.pk}"
