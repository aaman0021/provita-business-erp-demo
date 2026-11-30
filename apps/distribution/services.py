"""Distribution rules (week 3).

* A trip groups dispatched delivery orders that are not on another active trip.
* Vehicle Distribution assigns a vehicle, a driver and optionally a helper: the vehicle's papers and the
  driver's licence must be valid on the trip date, and none of them may be booked elsewhere that day
  (transport schedule or another trip). Planned → Vehicle assigned → On the road → Completed.
* Completing a trip records which deliveries reached the customer (they become Delivered in Sales);
  the others come back and can go on another trip.
* A completed trip gets one trip bill: distance × rate + other charges, posted to Transport costs.
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import VoucherSource
from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number
from apps.sales.models import DeliveryOrder, DeliveryStatus
from apps.sales.services import confirm_delivered
from apps.transport.models import CrewRole, TransportEmployee, Vehicle
from apps.transport.services import check_crew, check_vehicle

from .models import ACTIVE_TRIP_STATUSES, Trip, TripBill, TripStatus, TripStop

CENT = Decimal("0.01")


def trip_conflicts(kind, obj, start, end, exclude=None) -> list[str]:
    """Busy check for transport: active trips of this vehicle / crew member between start and end."""
    trips = Trip.objects.filter(status__in=ACTIVE_TRIP_STATUSES, trip_date__gte=start, trip_date__lte=end)
    if kind == "vehicle":
        trips = trips.filter(vehicle=obj)
    else:
        trips = trips.filter(Q(driver=obj) | Q(helper=obj))
    if isinstance(exclude, Trip):
        trips = trips.exclude(pk=exclude.pk)
    return [f"on trip {t} ({t.trip_date:%d %b})" for t in trips]


def _lock(trip) -> Trip:
    return Trip.objects.select_for_update().get(pk=trip.pk)


def _log(actor, trip, changes, request, action=Action.UPDATE):
    log_activity(actor=actor, action=action, entity=trip, changes=changes, request=request)


def deliveries_free_for_trip():
    """Dispatched delivery orders that are not on an active trip."""
    busy = TripStop.objects.filter(trip__status__in=ACTIVE_TRIP_STATUSES).values("delivery_id")
    return DeliveryOrder.objects.filter(status=DeliveryStatus.DISPATCHED).exclude(pk__in=busy)


@transaction.atomic
def create_trip(*, actor, trip_date, route, deliveries, notes="", request=None) -> Trip:
    ensure_can(actor, "distribution.manage")
    if not (route or "").strip():
        raise BusinessRuleError("Give the route.")
    if trip_date < timezone.localdate():
        raise BusinessRuleError("The trip date cannot be in the past.")
    deliveries = list(DeliveryOrder.objects.select_for_update().filter(pk__in=[d.pk for d in deliveries]))
    if not deliveries:
        raise BusinessRuleError("Choose at least one delivery order.")
    free = set(deliveries_free_for_trip().filter(pk__in=[d.pk for d in deliveries]).values_list("pk", flat=True))
    taken = [d.number for d in deliveries if d.pk not in free]
    if taken:
        raise BusinessRuleError(f"Already delivered or on another trip: {', '.join(taken)}.")
    trip = Trip.objects.create(trip_date=trip_date, route=route.strip(), notes=(notes or "").strip(), created_by=actor)
    assign_number(trip, "number", "TRIP")
    for n, delivery in enumerate(sorted(deliveries, key=lambda d: d.pk), start=1):
        TripStop.objects.create(trip=trip, delivery=delivery, sequence=n)
    _log(actor, trip, {"deliveries": ["", ", ".join(d.number for d in deliveries)]}, request, Action.CREATE)
    return trip


@transaction.atomic
def assign_vehicle(*, actor, trip, vehicle, driver, helper=None, request=None) -> Trip:
    """Vehicle Distribution: put a vehicle and crew on a planned (or re-assign an assigned) trip."""
    ensure_can(actor, "transport.manage")
    trip = _lock(trip)
    if trip.status not in (TripStatus.PLANNED, TripStatus.ASSIGNED):
        raise BusinessRuleError(f"{trip} is {trip.get_status_display().lower()}; the vehicle cannot be changed.")
    day = trip.trip_date
    # Lock the vehicle and crew rows: two assignments of the same truck cannot both pass the checks.
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
    crew = {
        m.pk: m
        for m in TransportEmployee.objects.select_for_update().filter(pk__in=[driver.pk, getattr(helper, "pk", None)])
    }
    driver, helper = crew[driver.pk], (crew[helper.pk] if helper is not None else None)
    check_vehicle(vehicle, day, day, exclude=trip)
    check_crew(driver, day, day, exclude=trip, role=CrewRole.DRIVER)
    if helper is not None:
        if helper.pk == driver.pk:
            raise BusinessRuleError("The helper cannot be the driver.")
        check_crew(helper, day, day, exclude=trip, role=CrewRole.HELPER)
    old = str(trip.vehicle or "—")
    trip.vehicle, trip.driver, trip.helper, trip.status = vehicle, driver, helper, TripStatus.ASSIGNED
    trip.save()
    _log(actor, trip, {"vehicle": [old, f"{vehicle} / {driver.employee.full_name}"]}, request)
    return trip


@transaction.atomic
def dispatch_trip(*, actor, trip, request=None) -> Trip:
    ensure_can(actor, "distribution.manage")
    trip = _lock(trip)
    if trip.status != TripStatus.ASSIGNED:
        raise BusinessRuleError("Only a trip with a vehicle assigned can leave.")
    if trip.trip_date > timezone.localdate():
        raise BusinessRuleError(f"{trip} is planned for {trip.trip_date:%d %b %Y}; it cannot leave before that day.")
    trip.status, trip.dispatched_at = TripStatus.DISPATCHED, timezone.now()
    trip.save(update_fields=["status", "dispatched_at"])
    _log(actor, trip, {"status": ["ASSIGNED", "IN_TRANSIT"]}, request)
    return trip


@transaction.atomic
def complete_trip(*, actor, trip, delivered_stop_ids, distance_km, request=None) -> Trip:
    """Record the outcome: stops in `delivered_stop_ids` reached the customer, the rest came back."""
    ensure_can(actor, "distribution.manage")
    trip = _lock(trip)
    if trip.status != TripStatus.DISPATCHED:
        raise BusinessRuleError("Only a trip on the road can be completed.")
    if not distance_km or distance_km < 1:
        raise BusinessRuleError("Enter the distance driven (km).")
    stops = list(trip.stops.select_related("delivery"))
    delivered = set(delivered_stop_ids)
    if delivered - {s.pk for s in stops}:
        raise BusinessRuleError("Some stops do not belong to this trip.")
    for stop in stops:
        stop.delivered = stop.pk in delivered
        stop.save(update_fields=["delivered"])
        if stop.delivered:
            confirm_delivered(actor=actor, delivery=stop.delivery, request=request)
    trip.status, trip.completed_at, trip.distance_km = TripStatus.COMPLETED, timezone.now(), distance_km
    trip.save(update_fields=["status", "completed_at", "distance_km"])
    back = [s.delivery.number for s in stops if not s.delivered]
    _log(actor, trip, {"status": ["IN_TRANSIT", "COMPLETED"], "returned": ["", ", ".join(back) or "none"]}, request)
    return trip


@transaction.atomic
def cancel_trip(*, actor, trip, request=None) -> Trip:
    ensure_can(actor, "distribution.manage")
    trip = _lock(trip)
    if trip.status not in (TripStatus.PLANNED, TripStatus.ASSIGNED):
        raise BusinessRuleError(f"{trip} is {trip.get_status_display().lower()} and cannot be cancelled.")
    old = trip.status
    trip.status = TripStatus.CANCELLED
    trip.save(update_fields=["status"])
    _log(actor, trip, {"status": [old, "CANCELLED"]}, request)
    return trip


@transaction.atomic
def create_trip_bill(*, actor, trip, bill_date, rate_per_km, paid_from, other_charges=0, request=None) -> TripBill:
    ensure_can(actor, "transport.expense")
    trip = _lock(trip)
    if trip.status != TripStatus.COMPLETED:
        raise BusinessRuleError("Only a completed trip is billed.")
    if TripBill.objects.filter(trip=trip).exists():
        raise BusinessRuleError(f"{trip} is already billed.")
    if not (paid_from.is_bank and paid_from.is_active):
        raise BusinessRuleError("Pay from an active bank or cash account.")
    if bill_date < trip.trip_date:
        raise BusinessRuleError("The bill date cannot be before the trip date.")
    rate = Decimal(rate_per_km or 0).quantize(CENT)
    other = Decimal(other_charges or 0).quantize(CENT)
    if rate <= 0 or other < 0:
        raise BusinessRuleError("The rate must be more than zero and other charges cannot be negative.")
    amount = (rate * trip.distance_km + other).quantize(CENT)
    bill = TripBill.objects.create(
        trip=trip,
        bill_date=bill_date,
        distance_km=trip.distance_km,
        rate_per_km=rate,
        other_charges=other,
        amount=amount,
        paid_from=paid_from,
        created_by=actor,
    )
    assign_number(bill, "number", "TB")
    text = f"{bill.number} {trip} {trip.vehicle} {trip.distance_km} km × {rate:,.2f}" + (
        f" + {other:,.2f}" if other else ""
    )
    bill.voucher = gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.TRANSPORT,
        source_ref=bill.number,
        narration=text,
        voucher_date=bill_date,
        lines=[(gl.TRANSPORT_COSTS, amount, 0, text), (paid_from.code, 0, amount, text)],
    )
    bill.save(update_fields=["voucher"])
    _log(actor, trip, {"bill": ["", f"{bill.number}: {amount:,.2f}"]}, request)
    return bill
