"""Distribution screens. Every view checks its permission on the server; rules live in services.py."""

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounting import services as gl
from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services as svc
from .forms import AssignForm, CompleteForm, TripBillForm, TripFilterForm, TripForm
from .models import Trip, TripBill, TripStatus


def _run(request, action, success, **kwargs):
    try:
        result = action(actor=request.user, request=request, **kwargs)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return None
    messages.success(request, success.format(result=result))
    return result


@require_permission("distribution.view")
def trip_list(request):
    form = TripFilterForm(request.GET or None)
    trips = Trip.objects.select_related("vehicle", "driver__employee").annotate(stop_count=Count("stops"))
    if form.is_valid() and form.cleaned_data["status"]:
        trips = trips.filter(status=form.cleaned_data["status"])
    return render(
        request,
        "distribution/trip_list.html",
        {
            "page": paginate(request, trips.order_by("-trip_date", "-id")),
            "filter_form": form,
            "waiting": svc.deliveries_free_for_trip().count(),
            "can_manage": can(request.user, "distribution.manage"),
        },
    )


@require_permission("distribution.manage")
def trip_create(request):
    form = TripForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        trip = _run(
            request,
            svc.create_trip,
            "{result} planned. Assign a vehicle next (Vehicle Distribution).",
            **form.cleaned_data,
        )
        if trip:
            return redirect("distribution:trip_detail", pk=trip.pk)
    return render(request, "distribution/trip_form.html", {"form": form})


@require_permission("distribution.view")
def trip_detail(request, pk):
    trip = get_object_or_404(
        Trip.objects.select_related("vehicle__vehicle_type", "driver__employee", "helper__employee", "created_by"),
        pk=pk,
    )
    user = request.user
    manage = can(user, "distribution.manage")
    bill = TripBill.objects.filter(trip=trip).select_related("voucher").first()
    return render(
        request,
        "distribution/trip_detail.html",
        {
            "trip": trip,
            "stops": trip.stops.select_related("delivery__sales_order__customer"),
            "bill": bill,
            "assign_form": AssignForm(
                initial={"vehicle": trip.vehicle_id, "driver": trip.driver_id, "helper": trip.helper_id}
            )
            if trip.status in (TripStatus.PLANNED, TripStatus.ASSIGNED) and can(user, "transport.manage")
            else None,
            "can_dispatch": manage and trip.status == TripStatus.ASSIGNED,
            "complete_form": CompleteForm() if manage and trip.status == TripStatus.DISPATCHED else None,
            "can_cancel": manage and trip.status in (TripStatus.PLANNED, TripStatus.ASSIGNED),
            "can_bill": bill is None and trip.status == TripStatus.COMPLETED and can(user, "transport.expense"),
            "timeline": ActivityLog.objects.filter(entity_type="Trip", entity_id=str(trip.pk)).order_by("created_at"),
        },
    )


@require_POST
@require_permission("transport.manage")
def trip_assign(request, pk):
    trip = get_object_or_404(Trip, pk=pk)
    form = AssignForm(request.POST)
    if form.is_valid():
        _run(request, svc.assign_vehicle, "{result}: vehicle and crew assigned.", trip=trip, **form.cleaned_data)
    else:
        messages.error(request, "Choose a vehicle and a driver.")
    if request.POST.get("next") == "board":
        return redirect("distribution:vehicle_board")
    return redirect("distribution:trip_detail", pk=trip.pk)


@require_POST
@require_permission("distribution.manage")
def trip_dispatch(request, pk):
    _run(request, svc.dispatch_trip, "{result} is on the road.", trip=get_object_or_404(Trip, pk=pk))
    return redirect("distribution:trip_detail", pk=pk)


@require_POST
@require_permission("distribution.manage")
def trip_complete(request, pk):
    trip = get_object_or_404(Trip, pk=pk)
    form = CompleteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter the distance driven (km).")
        return redirect("distribution:trip_detail", pk=pk)
    delivered = [int(v) for v in request.POST.getlist("delivered") if v.isdigit()]
    _run(
        request,
        svc.complete_trip,
        "{result} completed.",
        trip=trip,
        delivered_stop_ids=delivered,
        distance_km=form.cleaned_data["distance_km"],
    )
    return redirect("distribution:trip_detail", pk=pk)


@require_POST
@require_permission("distribution.manage")
def trip_cancel(request, pk):
    _run(
        request,
        svc.cancel_trip,
        "{result} cancelled; its deliveries are free again.",
        trip=get_object_or_404(Trip, pk=pk),
    )
    return redirect("distribution:trip_detail", pk=pk)


@require_permission("transport.manage")
def vehicle_board(request):
    """Vehicle Distribution: trips waiting for a vehicle, and what is already assigned."""
    open_trips = (
        Trip.objects.filter(status__in=[TripStatus.PLANNED, TripStatus.ASSIGNED])
        .select_related("vehicle", "driver__employee", "helper__employee")
        .annotate(stop_count=Count("stops"))
        .order_by("trip_date", "id")
    )
    return render(request, "distribution/vehicle_board.html", {"trips": open_trips, "form": AssignForm()})


@require_permission("transport.expense")
def bill_list(request):
    bills = TripBill.objects.select_related("trip__vehicle", "paid_from", "voucher")
    unbilled = (
        Trip.objects.filter(status=TripStatus.COMPLETED, bill__isnull=True)
        .select_related("vehicle")
        .order_by("trip_date")
    )
    return render(
        request,
        "distribution/bill_list.html",
        {"page": paginate(request, bills.order_by("-bill_date", "-id")), "unbilled": unbilled},
    )


@require_permission("transport.expense")
def bill_create(request, pk):
    gl.ensure_chart()
    trip = get_object_or_404(Trip.objects.select_related("vehicle"), pk=pk)
    form = TripBillForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        bill = _run(request, svc.create_trip_bill, "{result} recorded and posted.", trip=trip, **form.cleaned_data)
        if bill:
            return redirect("distribution:trip_detail", pk=trip.pk)
    return render(request, "distribution/bill_form.html", {"trip": trip, "form": form})
