"""Week 3 — transportation: vehicle papers, crew licences, no double booking, expenses and rent posted."""

from datetime import timedelta
from decimal import Decimal
from itertools import count

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, VoucherSource
from apps.accounts.models import Role
from apps.core.exceptions import BusinessRuleError
from apps.transport import services as svc
from apps.transport.models import (
    CrewRole,
    ExpenseCategory,
    Ownership,
    ScheduleStatus,
    TransportEmployee,
    Vehicle,
    VehicleType,
)

TODAY = timezone.localdate
_n = count(1)


@pytest.fixture
def make_vehicle(db):
    def _make(papers_until=None, **extra):
        n = next(_n)
        vtype, _ = VehicleType.objects.get_or_create(code="TRUCK", defaults={"name": "Truck", "capacity_kg": 5000})
        until = papers_until or TODAY() + timedelta(days=365)
        extra.setdefault("ownership", Ownership.OWNED)
        return Vehicle.objects.create(
            registration_no=f"DHAKA-TA {n:02d}-{n:04d}",
            vehicle_type=vtype,
            capacity_kg=5000,
            fitness_expiry=until,
            tax_token_expiry=until,
            insurance_expiry=until,
            route_permit_expiry=until,
            **extra,
        )

    return _make


@pytest.fixture
def make_crew(make_employee):
    def _make(role=CrewRole.DRIVER, licence_until=None, **extra):
        employee = make_employee(role=Role.EMPLOYEE).employee_record
        if role == CrewRole.DRIVER:
            extra.setdefault("licence_no", f"DK-{next(_n):06d}")
            extra.setdefault("licence_expiry", licence_until or TODAY() + timedelta(days=365))
        return TransportEmployee.objects.create(employee=employee, crew_role=role, **extra)

    return _make


def _bank():
    gl.ensure_chart()
    return Account.objects.get(code=gl.BANK)


def _book(actor, vehicle, start, end=None, driver=None, purpose="Supplier pick-up"):
    return svc.create_schedule(
        actor=actor, vehicle=vehicle, driver=driver, start_date=start, end_date=end or start, purpose=purpose
    )


@pytest.mark.django_db
class TestVehiclesAndCrew:
    def test_expired_papers_listed(self, make_vehicle):
        vehicle = make_vehicle()
        Vehicle.objects.filter(pk=vehicle.pk).update(insurance_expiry=TODAY() - timedelta(days=1))
        vehicle.refresh_from_db()
        assert vehicle.expired_documents() == ["Insurance"]
        assert vehicle.next_expiry == TODAY() - timedelta(days=1)

    def test_hired_vehicle_needs_owner(self, make_vehicle):
        vehicle = make_vehicle()
        vehicle.ownership = Ownership.RENTED
        with pytest.raises(ValidationError, match="owner"):
            vehicle.full_clean()

    def test_driver_needs_licence_in_database(self, make_employee):
        employee = make_employee(role=Role.EMPLOYEE).employee_record
        with pytest.raises(IntegrityError), transaction.atomic():
            TransportEmployee.objects.create(employee=employee, crew_role=CrewRole.DRIVER)

    def test_helper_needs_no_licence(self, make_crew):
        assert make_crew(role=CrewRole.HELPER).licence_valid()


@pytest.mark.django_db
class TestSchedule:
    def test_book_vehicle_and_driver(self, make_vehicle, make_crew, manager_emp):
        schedule = _book(manager_emp, make_vehicle(), TODAY(), TODAY() + timedelta(days=2), driver=make_crew())
        assert schedule.status == ScheduleStatus.PLANNED

    def test_vehicle_not_booked_twice(self, make_vehicle, manager_emp):
        vehicle = make_vehicle()
        _book(manager_emp, vehicle, TODAY(), TODAY() + timedelta(days=3))
        with pytest.raises(BusinessRuleError, match="already booked"):
            _book(manager_emp, vehicle, TODAY() + timedelta(days=3))
        _book(manager_emp, vehicle, TODAY() + timedelta(days=4))  # the day after is free

    def test_driver_not_booked_twice(self, make_vehicle, make_crew, manager_emp):
        driver = make_crew()
        _book(manager_emp, make_vehicle(), TODAY(), driver=driver)
        with pytest.raises(BusinessRuleError, match="already booked"):
            _book(manager_emp, make_vehicle(), TODAY(), driver=driver)

    def test_cancelled_booking_frees_the_vehicle(self, make_vehicle, manager_emp):
        vehicle = make_vehicle()
        first = _book(manager_emp, vehicle, TODAY())
        svc.cancel_schedule(actor=manager_emp, schedule=first)
        _book(manager_emp, vehicle, TODAY())

    def test_expired_papers_block_booking(self, make_vehicle, manager_emp):
        vehicle = make_vehicle(papers_until=TODAY() + timedelta(days=2))
        _book(manager_emp, vehicle, TODAY(), TODAY() + timedelta(days=2))
        with pytest.raises(BusinessRuleError, match="papers not valid"):
            _book(manager_emp, vehicle, TODAY() + timedelta(days=3))

    def test_expired_licence_blocks_booking(self, make_vehicle, make_crew, manager_emp):
        driver = make_crew(licence_until=TODAY() + timedelta(days=1))
        with pytest.raises(BusinessRuleError, match="licence"):
            _book(manager_emp, make_vehicle(), TODAY(), TODAY() + timedelta(days=5), driver=driver)

    def test_helper_cannot_drive_and_inactive_vehicle_refused(self, make_vehicle, make_crew, manager_emp):
        with pytest.raises(BusinessRuleError, match="not a driver"):
            _book(manager_emp, make_vehicle(), TODAY(), driver=make_crew(role=CrewRole.HELPER))
        with pytest.raises(BusinessRuleError, match="inactive"):
            _book(manager_emp, make_vehicle(is_active=False), TODAY())

    def test_staff_cannot_book(self, make_vehicle, staff_emp):
        with pytest.raises(PermissionDenied):
            _book(staff_emp, make_vehicle(), TODAY())

    def test_busy_check_hook_from_higher_layers(self, make_vehicle, manager_emp):
        vehicle = make_vehicle()

        def on_trip(kind, obj, start, end, exclude):
            return ["on trip TRIP-1"] if kind == "vehicle" and obj == vehicle else []

        svc.register_busy_check(on_trip)
        try:
            with pytest.raises(BusinessRuleError, match="TRIP-1"):
                _book(manager_emp, vehicle, TODAY())
        finally:
            svc._BUSY_CHECKS.remove(on_trip)


@pytest.mark.django_db
class TestExpensesAndRent:
    def test_expense_posts_transport_costs(self, make_vehicle, manager_emp):
        expense = svc.record_expense(
            actor=manager_emp,
            vehicle=make_vehicle(),
            expense_date=TODAY(),
            category=ExpenseCategory.FUEL,
            amount="4500",
            paid_from=_bank(),
            note="Diesel 40 L",
        )
        assert expense.number.startswith("TE-") and expense.voucher.source == VoucherSource.TRANSPORT
        assert gl.account(gl.TRANSPORT_COSTS).balance() == Decimal("4500.00")
        assert _bank().balance() == Decimal("-4500.00")

    def test_expense_rules(self, make_vehicle, manager_emp, staff_emp):
        vehicle = make_vehicle()
        with pytest.raises(BusinessRuleError, match="future"):
            svc.record_expense(
                actor=manager_emp,
                vehicle=vehicle,
                expense_date=TODAY() + timedelta(days=1),
                category="FUEL",
                amount="1",
                paid_from=_bank(),
            )
        with pytest.raises(BusinessRuleError, match="bank or cash"):
            svc.record_expense(
                actor=manager_emp,
                vehicle=vehicle,
                expense_date=TODAY(),
                category="FUEL",
                amount="1",
                paid_from=gl.account(gl.CAPITAL),
            )
        with pytest.raises(PermissionDenied):
            svc.record_expense(
                actor=staff_emp, vehicle=vehicle, expense_date=TODAY(), category="FUEL", amount="1", paid_from=_bank()
            )

    def test_rent_only_for_hired_vehicles_and_never_twice(self, make_vehicle, manager_emp):
        owned = make_vehicle()
        hired = make_vehicle(ownership=Ownership.RENTED, owner_name="Karim Transport")
        start = TODAY().replace(day=1)
        with pytest.raises(BusinessRuleError, match="company owned"):
            svc.pay_rent(
                actor=manager_emp,
                vehicle=owned,
                period_from=start,
                period_to=TODAY(),
                amount="1",
                paid_from=_bank(),
                payment_date=TODAY(),
            )
        rent = svc.pay_rent(
            actor=manager_emp,
            vehicle=hired,
            period_from=start,
            period_to=TODAY(),
            amount="35000",
            paid_from=_bank(),
            payment_date=TODAY(),
        )
        assert rent.number.startswith("TR-") and gl.account(gl.VEHICLE_RENT).balance() == Decimal("35000.00")
        with pytest.raises(BusinessRuleError, match="already paid"):
            svc.pay_rent(
                actor=manager_emp,
                vehicle=hired,
                period_from=TODAY(),
                period_to=TODAY() + timedelta(days=30),
                amount="1",
                paid_from=_bank(),
                payment_date=TODAY(),
            )


@pytest.mark.django_db
class TestScreens:
    def test_pages_render(self, client_for, manager_emp, make_vehicle, make_crew):
        make_vehicle(papers_until=TODAY() + timedelta(days=10))  # shows in the expiry warning
        make_crew()
        client = client_for(manager_emp)
        for name in (
            "vehicle_list",
            "vehicle_type_list",
            "crew_list",
            "schedule_list",
            "schedule_create",
            "expense_list",
            "expense_create",
            "rent_list",
            "rent_create",
        ):
            assert client.get(reverse(f"transport:{name}")).status_code == 200, name
        html = client.get(reverse("transport:schedule_list")).content.decode()
        assert "Papers expiring within 30 days" in html

    def test_expense_through_the_screen(self, client_for, manager_emp, make_vehicle):
        vehicle = make_vehicle()
        r = client_for(manager_emp).post(
            reverse("transport:expense_create"),
            {
                "vehicle": vehicle.pk,
                "expense_date": TODAY().isoformat(),
                "category": "TOLL",
                "amount": "350",
                "paid_from": _bank().pk,
                "reference": "",
                "note": "Bangabandhu bridge",
            },
        )
        assert r.status_code == 302 and vehicle.expenses.get().amount == Decimal("350.00")

    def test_staff_sees_vehicles_not_money(self, client_for, staff_emp):
        client = client_for(staff_emp)
        assert client.get(reverse("transport:vehicle_list")).status_code == 200
        assert client.get(reverse("transport:schedule_list")).status_code == 200
        assert client.get(reverse("transport:expense_list")).status_code == 403
        assert client.get(reverse("transport:schedule_create")).status_code == 403
