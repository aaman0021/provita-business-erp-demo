"""Transportation screens. Every view checks its permission on the server; rules live in services.py."""

from datetime import timedelta

from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounting import services as gl
from apps.accounts.permissions import can, require_permission
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services as svc
from .forms import ExpenseForm, RentForm, ScheduleForm
from .models import (
    EXPIRY_WARNING_DAYS,
    ScheduleStatus,
    TransportEmployee,
    TransportExpense,
    TransportRent,
    TransportSchedule,
    Vehicle,
)


@require_permission("transport.view")
def schedule_list(request):
    show = request.GET.get("show", "upcoming")
    schedules = TransportSchedule.objects.select_related("vehicle", "driver__employee", "created_by")
    if show == "upcoming":
        schedules = schedules.filter(status=ScheduleStatus.PLANNED, end_date__gte=timezone.localdate())
    soon = timezone.localdate() + timedelta(days=EXPIRY_WARNING_DAYS)
    expiring = [
        v for v in Vehicle.objects.filter(is_active=True).select_related("vehicle_type") if v.next_expiry <= soon
    ]
    licences = TransportEmployee.objects.filter(is_active=True, licence_expiry__lte=soon).select_related("employee")
    return render(
        request,
        "transport/schedule_list.html",
        {
            "page": paginate(request, schedules.order_by("start_date", "id")),
            "show": show,
            "expiring": expiring,
            "licences": licences,
            "can_manage": can(request.user, "transport.manage"),
        },
    )


@require_permission("transport.manage")
def schedule_create(request):
    form = ScheduleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            schedule = svc.create_schedule(actor=request.user, request=request, **form.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Booked: {schedule}.")
            return redirect("transport:schedule_list")
    return render(request, "transport/schedule_form.html", {"form": form})


@require_POST
@require_permission("transport.manage")
def schedule_cancel(request, pk):
    try:
        svc.cancel_schedule(actor=request.user, schedule=get_object_or_404(TransportSchedule, pk=pk), request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Booking cancelled.")
    return redirect("transport:schedule_list")


@require_permission("transport.expense")
def expense_list(request):
    q = (request.GET.get("q") or "").strip()
    expenses = TransportExpense.objects.select_related("vehicle", "paid_from", "voucher")
    if q:
        expenses = expenses.filter(
            Q(number__icontains=q) | Q(vehicle__registration_no__icontains=q) | Q(note__icontains=q)
        )
    month = timezone.localdate().replace(day=1)
    this_month = TransportExpense.objects.filter(expense_date__gte=month).aggregate(t=Sum("amount"))["t"] or 0
    return render(
        request,
        "transport/expense_list.html",
        {"page": paginate(request, expenses.order_by("-expense_date", "-id")), "q": q, "this_month": this_month},
    )


@require_permission("transport.expense")
def expense_create(request):
    gl.ensure_chart()
    form = ExpenseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            expense = svc.record_expense(actor=request.user, request=request, **form.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{expense} recorded and posted ({expense.voucher}).")
            return redirect("transport:expense_list")
    return render(request, "transport/expense_form.html", {"form": form, "title": "New transport expense"})


@require_permission("transport.expense")
def rent_list(request):
    rents = TransportRent.objects.select_related("vehicle", "paid_from", "voucher")
    return render(
        request, "transport/rent_list.html", {"page": paginate(request, rents.order_by("-period_from", "-id"))}
    )


@require_permission("transport.expense")
def rent_create(request):
    gl.ensure_chart()
    form = RentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            rent = svc.pay_rent(actor=request.user, request=request, **form.cleaned_data)
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{rent} recorded and posted ({rent.voucher}).")
            return redirect("transport:rent_list")
    return render(request, "transport/expense_form.html", {"form": form, "title": "Pay vehicle rent", "rent": True})
