"""Week 3 — distribution: trips, vehicle distribution (no double booking, papers, licences), dispatch,
delivery confirmation and trip bills."""

from datetime import timedelta
from decimal import Decimal
from itertools import count

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, VoucherSource
from apps.accounts.models import Role
from apps.core.exceptions import BusinessRuleError
from apps.distribution import services as svc
from apps.distribution.models import TripStatus
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock
from apps.sales import services as sales
from apps.sales.models import Customer, DeliveryStatus
from apps.transport import services as transport
from apps.transport.models import CrewRole, TransportEmployee, Vehicle, VehicleType

TODAY = timezone.localdate
_n = count(1)


@pytest.fixture
def make_vehicle(db):
    def _make(papers_until=None):
        n = next(_n)
        vtype, _ = VehicleType.objects.get_or_create(code="TRUCK", defaults={"name": "Truck"})
        until = papers_until or TODAY() + timedelta(days=365)
        return Vehicle.objects.create(
            registration_no=f"TEST-TA {n:04d}",
            vehicle_type=vtype,
            capacity_kg=5000,
            fitness_expiry=until,
            tax_token_expiry=until,
            insurance_expiry=until,
            route_permit_expiry=until,
        )

    return _make


@pytest.fixture
def make_crew(make_employee):
    def _make(role=CrewRole.DRIVER):
        employee = make_employee(role=Role.EMPLOYEE).employee_record
        extra = (
            {"licence_no": f"L-{next(_n)}", "licence_expiry": TODAY() + timedelta(days=365)}
            if role == CrewRole.DRIVER
            else {}
        )
        return TransportEmployee.objects.create(employee=employee, crew_role=role, **extra)

    return _make


@pytest.fixture
def dispatched(make_product, staff_emp, manager_emp, admin_emp):
    """Make n dispatched delivery orders (one per new customer)."""

    def _make(n=2):
        product = make_product()
        adjust_stock(actor=admin_emp, product=product, direction="IN", quantity=100, reason=Reason.OPENING_BALANCE)
        result = []
        for _ in range(n):
            k = next(_n)
            customer = Customer.objects.create(code=f"DC-{k}", name=f"Customer {k}", credit_limit=Decimal("100000"))
            order = sales.create_feed_order(
                actor=staff_emp, customer=customer, order_date=TODAY(), lines=[{"product": product, "quantity": 5}]
            )
            sales.submit_order(actor=staff_emp, order=order)
            sales.approve_order(actor=manager_emp, order=order)
            result.append(
                sales.create_delivery(
                    actor=staff_emp, order=order, quantities={order.lines.get().pk: 5}, delivery_date=TODAY()
                )
            )
        return result

    return _make


def _trip(actor, deliveries, day=None):
    return svc.create_trip(actor=actor, trip_date=day or TODAY(), route="Bogura → Sherpur", deliveries=deliveries)


@pytest.fixture
def on_road(dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
    deliveries = dispatched(2)
    trip = _trip(staff_emp, deliveries)
    svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=make_vehicle(), driver=make_crew())
    svc.dispatch_trip(actor=staff_emp, trip=trip)
    trip.refresh_from_db()
    return trip, deliveries


@pytest.mark.django_db
class TestTrips:
    def test_plan_assign_dispatch(self, on_road):
        trip, _ = on_road
        assert trip.status == TripStatus.DISPATCHED and trip.number.startswith("TRIP-") and trip.stops.count() == 2

    def test_delivery_only_on_one_active_trip(self, dispatched, staff_emp):
        deliveries = dispatched(1)
        _trip(staff_emp, deliveries)
        with pytest.raises(BusinessRuleError, match="on another trip"):
            _trip(staff_emp, deliveries)

    def test_cancelled_trip_frees_its_deliveries(self, dispatched, staff_emp):
        deliveries = dispatched(1)
        trip = _trip(staff_emp, deliveries)
        svc.cancel_trip(actor=staff_emp, trip=trip)
        _trip(staff_emp, deliveries)

    def test_past_trip_date_refused(self, dispatched, staff_emp):
        with pytest.raises(BusinessRuleError, match="past"):
            _trip(staff_emp, dispatched(1), day=TODAY() - timedelta(days=1))

    def test_complete_confirms_delivered_and_returns_the_rest(self, on_road, staff_emp):
        trip, (first, second) = on_road
        stop_first = trip.stops.get(delivery=first)
        svc.complete_trip(actor=staff_emp, trip=trip, delivered_stop_ids=[stop_first.pk], distance_km=84)
        first.refresh_from_db()
        second.refresh_from_db()
        trip.refresh_from_db()
        assert trip.status == TripStatus.COMPLETED and trip.distance_km == 84
        assert first.status == DeliveryStatus.DELIVERED and second.status == DeliveryStatus.DISPATCHED
        assert list(svc.deliveries_free_for_trip()) == [second]  # brought back: can go on another trip

    def test_cannot_dispatch_without_vehicle_or_before_the_day(
        self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp
    ):
        trip = _trip(staff_emp, dispatched(1))
        with pytest.raises(BusinessRuleError, match="vehicle assigned"):
            svc.dispatch_trip(actor=staff_emp, trip=trip)
        later = _trip(staff_emp, dispatched(1), day=TODAY() + timedelta(days=2))
        svc.assign_vehicle(actor=manager_emp, trip=later, vehicle=make_vehicle(), driver=make_crew())
        with pytest.raises(BusinessRuleError, match="cannot leave before"):
            svc.dispatch_trip(actor=staff_emp, trip=later)

    def test_hr_and_employee_refused(self, dispatched, make_employee):
        deliveries = dispatched(1)
        for role in (Role.HR_OFFICER, Role.EMPLOYEE):
            with pytest.raises(PermissionDenied):
                _trip(make_employee(role=role), deliveries)


@pytest.mark.django_db
class TestVehicleDistribution:
    def test_vehicle_not_on_two_trips_the_same_day(self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        vehicle = make_vehicle()
        a, b = _trip(staff_emp, dispatched(1)), _trip(staff_emp, dispatched(1))
        svc.assign_vehicle(actor=manager_emp, trip=a, vehicle=vehicle, driver=make_crew())
        with pytest.raises(BusinessRuleError, match="already booked"):
            svc.assign_vehicle(actor=manager_emp, trip=b, vehicle=vehicle, driver=make_crew())

    def test_driver_not_on_two_trips_the_same_day(self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        driver = make_crew()
        a, b = _trip(staff_emp, dispatched(1)), _trip(staff_emp, dispatched(1))
        svc.assign_vehicle(actor=manager_emp, trip=a, vehicle=make_vehicle(), driver=driver)
        with pytest.raises(BusinessRuleError, match="already booked"):
            svc.assign_vehicle(actor=manager_emp, trip=b, vehicle=make_vehicle(), driver=driver)

    def test_reassigning_the_same_trip_is_allowed(self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        vehicle, driver = make_vehicle(), make_crew()
        trip = _trip(staff_emp, dispatched(1))
        svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=vehicle, driver=driver)
        svc.assign_vehicle(
            actor=manager_emp, trip=trip, vehicle=vehicle, driver=driver
        )  # its own booking is not a clash

    def test_schedule_and_trip_see_each_other(self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        vehicle = make_vehicle()
        transport.create_schedule(
            actor=manager_emp, vehicle=vehicle, start_date=TODAY(), end_date=TODAY(), purpose="Workshop"
        )
        trip = _trip(staff_emp, dispatched(1))
        with pytest.raises(BusinessRuleError, match="Workshop"):
            svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=vehicle, driver=make_crew())
        other = make_vehicle()
        svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=other, driver=make_crew())
        with pytest.raises(BusinessRuleError, match="on trip"):
            transport.create_schedule(
                actor=manager_emp, vehicle=other, start_date=TODAY(), end_date=TODAY(), purpose="Pick-up"
            )

    def test_expired_papers_and_wrong_crew_refused(self, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        trip = _trip(staff_emp, dispatched(1))
        with pytest.raises(BusinessRuleError, match="papers not valid"):
            svc.assign_vehicle(
                actor=manager_emp,
                trip=trip,
                vehicle=make_vehicle(papers_until=TODAY() - timedelta(days=1)),
                driver=make_crew(),
            )
        with pytest.raises(BusinessRuleError, match="not a driver"):
            svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=make_vehicle(), driver=make_crew(CrewRole.HELPER))
        driver = make_crew()
        with pytest.raises(BusinessRuleError, match="not a helper"):
            svc.assign_vehicle(actor=manager_emp, trip=trip, vehicle=make_vehicle(), driver=driver, helper=make_crew())

    def test_staff_cannot_assign(self, dispatched, make_vehicle, make_crew, staff_emp):
        trip = _trip(staff_emp, dispatched(1))
        with pytest.raises(PermissionDenied):
            svc.assign_vehicle(actor=staff_emp, trip=trip, vehicle=make_vehicle(), driver=make_crew())


@pytest.mark.django_db
class TestTripBill:
    def _bank(self):
        gl.ensure_chart()
        return Account.objects.get(code=gl.BANK)

    def test_bill_amount_and_posting(self, on_road, staff_emp, manager_emp):
        trip, _ = on_road
        svc.complete_trip(
            actor=staff_emp,
            trip=trip,
            delivered_stop_ids=list(trip.stops.values_list("pk", flat=True)),
            distance_km=120,
        )
        bill = svc.create_trip_bill(
            actor=manager_emp,
            trip=trip,
            bill_date=TODAY(),
            rate_per_km="45",
            other_charges="600",
            paid_from=self._bank(),
        )
        assert bill.amount == Decimal("6000.00")  # 120 × 45 + 600
        assert bill.voucher.source == VoucherSource.TRANSPORT and gl.account(gl.TRANSPORT_COSTS).balance() == Decimal(
            "6000.00"
        )
        with pytest.raises(BusinessRuleError, match="already billed"):
            svc.create_trip_bill(
                actor=manager_emp, trip=trip, bill_date=TODAY(), rate_per_km="1", paid_from=self._bank()
            )

    def test_only_completed_trips_billed(self, on_road, manager_emp):
        trip, _ = on_road
        with pytest.raises(BusinessRuleError, match="completed"):
            svc.create_trip_bill(
                actor=manager_emp, trip=trip, bill_date=TODAY(), rate_per_km="45", paid_from=self._bank()
            )

    def test_staff_cannot_bill(self, on_road, staff_emp):
        trip, _ = on_road
        svc.complete_trip(actor=staff_emp, trip=trip, delivered_stop_ids=[], distance_km=10)
        with pytest.raises(PermissionDenied):
            svc.create_trip_bill(
                actor=staff_emp, trip=trip, bill_date=TODAY(), rate_per_km="45", paid_from=self._bank()
            )


@pytest.mark.django_db
class TestScreens:
    def test_trip_through_the_screens(self, client_for, dispatched, make_vehicle, make_crew, staff_emp, manager_emp):
        deliveries = dispatched(2)
        vehicle, driver = make_vehicle(), make_crew()
        r = client_for(staff_emp).post(
            reverse("distribution:trip_create"),
            {
                "trip_date": TODAY().isoformat(),
                "route": "Bogura → Dhunat",
                "deliveries": [d.pk for d in deliveries],
                "notes": "",
            },
        )
        assert r.status_code == 302
        trip = deliveries[0].trip_stops.get().trip
        r = client_for(manager_emp).post(
            reverse("distribution:trip_assign", args=[trip.pk]),
            {"vehicle": vehicle.pk, "driver": driver.pk, "helper": "", "next": "board"},
        )
        assert r.status_code == 302 and r.url == reverse("distribution:vehicle_board")
        client = client_for(staff_emp)
        client.post(reverse("distribution:trip_dispatch", args=[trip.pk]))
        stop_ids = list(trip.stops.values_list("pk", flat=True))
        client.post(reverse("distribution:trip_complete", args=[trip.pk]), {"distance_km": "60", "delivered": stop_ids})
        trip.refresh_from_db()
        assert trip.status == TripStatus.COMPLETED
        html = client_for(manager_emp).get(reverse("distribution:trip_detail", args=[trip.pk])).content.decode()
        assert "Trip bill" in html and "Delivered" in html

    def test_pages_render(self, client_for, manager_emp, on_road):
        client = client_for(manager_emp)
        trip, _ = on_road
        for url in (
            reverse("distribution:trip_list"),
            reverse("distribution:trip_create"),
            reverse("distribution:vehicle_board"),
            reverse("distribution:bill_list"),
            reverse("distribution:trip_detail", args=[trip.pk]),
        ):
            assert client.get(url).status_code == 200, url

    def test_staff_cannot_open_vehicle_board_or_bills(self, client_for, staff_emp):
        client = client_for(staff_emp)
        assert client.get(reverse("distribution:trip_list")).status_code == 200
        assert client.get(reverse("distribution:vehicle_board")).status_code == 403
        assert client.get(reverse("distribution:bill_list")).status_code == 403
