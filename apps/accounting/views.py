"""GL voucher screens. Rules live in services.py; every view checks its permission on the server."""

from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.pagination import paginate

from . import services
from .forms import VoucherFilterForm, VoucherForm, VoucherLineFormSet
from .models import Voucher, VoucherStatus


@require_permission("accounting.view")
def voucher_list(request):
    services.ensure_chart()
    form = VoucherFilterForm(request.GET or None)
    vouchers = Voucher.objects.select_related("voucher_type", "created_by", "posted_by").annotate(
        amount=Sum("lines__debit"), line_count=Count("lines")
    )
    if form.is_valid():
        data = form.cleaned_data
        if q := data["q"].strip():
            vouchers = vouchers.filter(Q(number__icontains=q) | Q(narration__icontains=q) | Q(source_ref__icontains=q))
        if data["status"]:
            vouchers = vouchers.filter(status=data["status"])
        if data["voucher_type"]:
            vouchers = vouchers.filter(voucher_type=data["voucher_type"])
    counts = dict(Voucher.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    return render(
        request,
        "accounting/voucher_list.html",
        {
            "page": paginate(request, vouchers.order_by("-voucher_date", "-id")),
            "filter_form": form,
            "drafts": counts.get(VoucherStatus.DRAFT, 0),
            "can_create": can(request.user, "voucher.create"),
        },
    )


@require_permission("voucher.create")
def voucher_create(request):
    services.ensure_chart()
    header = VoucherForm(request.POST or None)
    lines = VoucherLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        data = header.cleaned_data
        try:
            voucher = services.create_voucher(
                actor=request.user,
                voucher_type=data["voucher_type"],
                voucher_date=data["voucher_date"],
                narration=data["narration"],
                lines=lines.line_data(),
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{voucher} saved as a draft. Another person must post it (maker–checker).")
            return redirect("accounting:voucher_detail", pk=voucher.pk)
    return render(request, "accounting/voucher_form.html", {"header": header, "lines": lines})


@require_permission("accounting.view")
def voucher_detail(request, pk):
    voucher = get_object_or_404(
        Voucher.objects.select_related("voucher_type", "created_by", "posted_by", "reversal_of"), pk=pk
    )
    debit, credit = voucher.totals()
    is_draft, is_posted = voucher.status == VoucherStatus.DRAFT, voucher.status == VoucherStatus.POSTED
    return render(
        request,
        "accounting/voucher_detail.html",
        {
            "voucher": voucher,
            "lines": voucher.lines.select_related("account__group"),
            "debit": debit,
            "credit": credit,
            "reversed_by": getattr(voucher, "reversed_by", None) if hasattr(voucher, "reversed_by") else None,
            "can_post": is_draft and can(request.user, "voucher.post") and voucher.created_by_id != request.user.pk,
            "own_draft": is_draft and voucher.created_by_id == request.user.pk,
            "can_delete": is_draft and (voucher.created_by_id == request.user.pk or request.user.is_admin),
            "can_reverse": is_posted and voucher.source == "MANUAL" and can(request.user, "voucher.reverse"),
            "timeline": ActivityLog.objects.filter(entity_type="Voucher", entity_id=str(voucher.pk)).order_by(
                "created_at"
            ),
        },
    )


@require_POST
@require_permission("voucher.post")
def voucher_post(request, pk):
    voucher = get_object_or_404(Voucher, pk=pk)
    try:
        services.post_voucher(actor=request.user, voucher=voucher, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{voucher} posted.")
    return redirect("accounting:voucher_detail", pk=voucher.pk)


@require_POST
@require_permission("voucher.reverse")
def voucher_reverse(request, pk):
    voucher = get_object_or_404(Voucher, pk=pk)
    try:
        reversal = services.reverse_voucher(
            actor=request.user, voucher=voucher, reason=request.POST.get("reason", ""), request=request
        )
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("accounting:voucher_detail", pk=voucher.pk)
    messages.success(request, f"{voucher} reversed by {reversal}.")
    return redirect("accounting:voucher_detail", pk=reversal.pk)


@require_POST
@require_permission("voucher.create")
def voucher_delete(request, pk):
    voucher = get_object_or_404(Voucher, pk=pk)
    label = str(voucher)
    try:
        services.delete_draft(actor=request.user, voucher=voucher, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("accounting:voucher_detail", pk=voucher.pk)
    messages.success(request, f"Draft {label} deleted.")
    return redirect("accounting:voucher_list")
