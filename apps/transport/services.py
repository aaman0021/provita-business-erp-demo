"""Transportation rules (week 3).

* A vehicle is used only while active and while all its papers (fitness, tax token, insurance, route
  permit) are valid; a driver only with a valid licence.
* Nothing is booked twice: a vehicle or a crew member cannot have two schedules — or a schedule and a
  distribution trip — on the same day. Higher layers (distribution) add their own bookings to the check
  through `register_busy_check`, so this module never imports them.
* Expenses and rent are posted to the books at once (Dr Transport costs / Vehicle rent, Cr bank or cash).
  Rent periods of one vehicle never overlap.
"""

from collections.abc import Callable
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounting import services as gl
from apps.accounting.models import Account, VoucherSource
from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number

from .models import (
    CrewRole,
    Ownership,
    ScheduleStatus,
    TransportEmployee,
    TransportExpense,
    TransportRent,
    TransportSchedule,
    Vehicle,
)

CENT = Decimal("0.01")

# Each check: (kind, obj, start, end, exclude) -> list of human-readable conflicts.
# kind is "vehicle" or "crew"; exclude is whatever the caller is re-checking (or None).
_BUSY_CHECKS: list[Callable] = []


def register_busy_check(check: Callable) -> None:
    if check not in _BUSY_CHECKS:
        _BUSY_CHECKS.append(check)


def _schedule_conflicts(kind, obj, start, end, exclude=None) -> list[str]:
    schedules = TransportSchedule.objects.filter(
        status=ScheduleStatus.PLANNED, start_date__lte=end, end_date__gte=start
    )
    schedules = schedules.filter(vehicle=obj) if kind == "vehicle" else schedules.filter(driver=obj)
    if isinstance(exclude, TransportSchedule):
        schedules = schedules.exclude(pk=exclude.pk)
    return [f"scheduled {s.start_date:%d %b}–{s.end_date:%d %b} ({s.purpose})" for s in schedules]


def conflicts(kind: str, obj, start, end, exclude=None) -> list[str]:
    found = _schedule_conflicts(kind, obj, start, end, exclude)
    for check in _BUSY_CHECKS:
        found += check(kind, obj, start, end, exclude)
    return found


def check_vehicle(vehicle: Vehicle, start, end, exclude=None) -> None:
    """Raise unless the vehicle may be used from start to end."""
    if not vehicle.is_active:
        raise BusinessRuleError(f"Vehicle {vehicle} is inactive.")
    expired = vehicle.expired_documents(on=end)
    if expired:
        raise BusinessRuleError(f"Vehicle {vehicle} has papers not valid on {end:%d %b %Y}: {', '.join(expired)}.")
    busy = conflicts("vehicle", vehicle, start, end, exclude)
    if busy:
        raise BusinessRuleError(f"Vehicle {vehicle} is already booked: {'; '.join(busy)}.")


def check_crew(member: TransportEmployee, start, end, exclude=None, *, role=CrewRole.DRIVER) -> None:
    """Raise unless the crew member may work from start to end in the given role."""
    if not member.is_active:
        raise BusinessRuleError(f"{member.employee.full_name} is not active in the transport crew.")
    if member.crew_role != role:
        raise BusinessRuleError(f"{member.employee.full_name} is not a {role.label.lower()}.")
    if not member.licence_valid(on=end):
        raise BusinessRuleError(f"{member.employee.full_name}'s driving licence is not valid on {end:%d %b %Y}.")
    busy = conflicts("crew", member, start, end, exclude)
    if busy:
        raise BusinessRuleError(f"{member.employee.full_name} is already booked: {'; '.join(busy)}.")


# --- Schedule ---------------------------------------------------------------------------------------------


@transaction.atomic
def create_schedule(*, actor, vehicle, start_date, end_date, purpose, driver=None, request=None) -> TransportSchedule:
    ensure_can(actor, "transport.manage")
    if end_date < start_date:
        raise BusinessRuleError("The end date cannot be before the start date.")
    if not (purpose or "").strip():
        raise BusinessRuleError("Give the purpose of the booking.")
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)  # one booking of a vehicle at a time
    check_vehicle(vehicle, start_date, end_date)
    if driver is not None:
        driver = TransportEmployee.objects.select_for_update().get(pk=driver.pk)
        check_crew(driver, start_date, end_date)
    schedule = TransportSchedule.objects.create(
        vehicle=vehicle,
        driver=driver,
        start_date=start_date,
        end_date=end_date,
        purpose=purpose.strip(),
        created_by=actor,
    )
    log_activity(actor=actor, action=Action.CREATE, entity=schedule, request=request)
    return schedule


@transaction.atomic
def cancel_schedule(*, actor, schedule, request=None) -> TransportSchedule:
    ensure_can(actor, "transport.manage")
    schedule = TransportSchedule.objects.select_for_update().get(pk=schedule.pk)
    if schedule.status != ScheduleStatus.PLANNED:
        raise BusinessRuleError("This booking is already cancelled.")
    schedule.status = ScheduleStatus.CANCELLED
    schedule.save(update_fields=["status"])
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=schedule,
        changes={"status": ["PLANNED", "CANCELLED"]},
        request=request,
    )
    return schedule


# --- Expenses and rent ------------------------------------------------------------------------------------


def _check_payment_account(account: Account) -> None:
    if not (account.is_bank and account.is_active):
        raise BusinessRuleError("Pay from an active bank or cash account.")


def _post(actor, *, number, debit_code, credit_code, amount, on, text):
    return gl.post_system_voucher(
        actor=actor,
        source=VoucherSource.TRANSPORT,
        source_ref=number,
        narration=text,
        voucher_date=on,
        lines=[(debit_code, amount, 0, text), (credit_code, 0, amount, text)],
    )


@transaction.atomic
def record_expense(
    *, actor, vehicle, expense_date, category, amount, paid_from, reference="", note="", request=None
) -> TransportExpense:
    ensure_can(actor, "transport.expense")
    _check_payment_account(paid_from)
    amount = Decimal(amount or 0).quantize(CENT)
    if amount <= 0:
        raise BusinessRuleError("The amount must be more than zero.")
    if expense_date > timezone.localdate():
        raise BusinessRuleError("The expense date cannot be in the future.")
    expense = TransportExpense.objects.create(
        vehicle=vehicle,
        expense_date=expense_date,
        category=category,
        amount=amount,
        paid_from=paid_from,
        reference=(reference or "").strip(),
        note=(note or "").strip(),
        created_by=actor,
    )
    assign_number(expense, "number", "TE")
    text = f"{expense.number} {expense.get_category_display()} for {vehicle}" + (
        f" — {expense.note}" if expense.note else ""
    )
    expense.voucher = _post(
        actor,
        number=expense.number,
        debit_code=gl.TRANSPORT_COSTS,
        credit_code=paid_from.code,
        amount=amount,
        on=expense_date,
        text=text,
    )
    expense.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=expense, changes={"amount": ["", f"{amount:,.2f}"]}, request=request
    )
    return expense


@transaction.atomic
def pay_rent(
    *, actor, vehicle, period_from, period_to, amount, paid_from, payment_date, reference="", request=None
) -> TransportRent:
    ensure_can(actor, "transport.expense")
    _check_payment_account(paid_from)
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
    if vehicle.ownership != Ownership.RENTED:
        raise BusinessRuleError(f"{vehicle} is company owned; rent is paid only for hired vehicles.")
    if period_to < period_from:
        raise BusinessRuleError("The period end cannot be before its start.")
    if payment_date > timezone.localdate():
        raise BusinessRuleError("The payment date cannot be in the future.")
    overlap = TransportRent.objects.filter(
        vehicle=vehicle, period_from__lte=period_to, period_to__gte=period_from
    ).first()
    if overlap:
        raise BusinessRuleError(
            f"Rent for {vehicle} from {overlap.period_from:%d %b} to {overlap.period_to:%d %b %Y} "
            f"is already paid ({overlap})."
        )
    amount = Decimal(amount or 0).quantize(CENT)
    if amount <= 0:
        raise BusinessRuleError("The amount must be more than zero.")
    rent = TransportRent.objects.create(
        vehicle=vehicle,
        period_from=period_from,
        period_to=period_to,
        amount=amount,
        paid_from=paid_from,
        payment_date=payment_date,
        reference=(reference or "").strip(),
        created_by=actor,
    )
    assign_number(rent, "number", "TR")
    text = f"{rent.number} rent for {vehicle} ({vehicle.owner_name}) {period_from:%d %b}–{period_to:%d %b %Y}"
    rent.voucher = _post(
        actor,
        number=rent.number,
        debit_code=gl.VEHICLE_RENT,
        credit_code=paid_from.code,
        amount=amount,
        on=payment_date,
        text=text,
    )
    rent.save(update_fields=["voucher"])
    log_activity(
        actor=actor, action=Action.CREATE, entity=rent, changes={"amount": ["", f"{amount:,.2f}"]}, request=request
    )
    return rent
