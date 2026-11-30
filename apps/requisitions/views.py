from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, ensure_can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.forms import ReasonForm
from apps.core.pagination import paginate

from . import services
from .forms import IssueForm, SRFilterForm, SRHeaderForm, SRLineFormSet
from .models import ISSUABLE_STATUSES, SRStatus, StoreIssue, StoreRequisition


def _sr_list(request, *, title, subtitle, fixed_statuses=None):
    form = SRFilterForm(request.GET or None)
    srs = StoreRequisition.objects.select_related("created_by").annotate(line_count=Count("lines"))
    visible = StoreRequisition.objects.all()
    if not can(request.user, "requisition.view_all"):
        # Requesters outside the store see only their own requisitions (server-side, not just hidden).
        srs = srs.filter(created_by=request.user)
        visible = visible.filter(created_by=request.user)
    if fixed_statuses:
        srs = srs.filter(status__in=fixed_statuses)
    if form.is_valid():
        data = form.cleaned_data
        q = data["q"].strip()
        if q:
            srs = srs.filter(
                Q(sr_number__icontains=q)
                | Q(department__icontains=q)
                | Q(purpose__icontains=q)
                | Q(created_by__employee_id__icontains=q)
                | Q(created_by__full_name__icontains=q)
            )
        if data["status"] and not fixed_statuses:
            srs = srs.filter(status=data["status"])
        if data["mine"]:
            srs = srs.filter(created_by=request.user)
    counts = dict(visible.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    return render(
        request,
        "requisitions/sr_list.html",
        {
            "page": paginate(request, srs.order_by("-created_at", "-id")),
            "filter_form": form,
            "title": title,
            "subtitle": subtitle,
            "fixed": bool(fixed_statuses),
            "status_counts": [(s, label, counts.get(s, 0)) for s, label in SRStatus.choices],
            "can_create": can(request.user, "requisition.create"),
        },
    )


@require_permission("requisition.view")
def sr_list(request):
    return _sr_list(request, title="Store requisitions", subtitle="Requests for materials from the store.")


@require_permission("requisition.approve")
def sr_approvals(request):
    return _sr_list(
        request,
        title="Requisitions to approve",
        subtitle="Submitted requisitions. Managers cannot approve their own requests.",
        fixed_statuses=[SRStatus.SUBMITTED],
    )


@require_permission("requisition.issue")
def sr_to_issue(request):
    return _sr_list(
        request,
        title="Waiting to be issued",
        subtitle="Approved requisitions the store still has to hand out.",
        fixed_statuses=list(ISSUABLE_STATUSES),
    )


def _initial_lines(sr):
    return [
        {"product": line.product_id, "quantity": line.quantity_requested, "remarks": line.remarks}
        for line in sr.lines.all()
    ]


@require_permission("requisition.create")
def sr_create(request):
    header = SRHeaderForm(request.POST or None, user=request.user)
    lines = SRLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        try:
            sr = services.create_requisition(
                actor=request.user, lines=lines.line_data(), request=request, **header.cleaned_data
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{sr} saved as a draft. Submit it when it is ready.")
            return redirect("requisitions:sr_detail", pk=sr.pk)
    return render(request, "requisitions/sr_form.html", {"header": header, "lines": lines, "is_new": True})


@require_permission("requisition.edit_draft")
def sr_update(request, pk):
    sr = get_object_or_404(StoreRequisition, pk=pk)
    ensure_can(request.user, "requisition.edit_draft", sr)
    if sr.status != SRStatus.DRAFT:
        messages.error(request, f"{sr} is {sr.get_status_display().lower()} and can no longer be edited.")
        return redirect("requisitions:sr_detail", pk=sr.pk)
    header = SRHeaderForm(request.POST or None, instance=sr)
    lines = SRLineFormSet(request.POST or None, prefix="lines", initial=None if request.POST else _initial_lines(sr))
    if request.method == "POST" and header.is_valid() and lines.is_valid():
        try:
            services.update_requisition(
                actor=request.user, sr=sr, lines=lines.line_data(), request=request, **header.cleaned_data
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{sr} updated.")
            return redirect("requisitions:sr_detail", pk=sr.pk)
    return render(request, "requisitions/sr_form.html", {"header": header, "lines": lines, "sr": sr, "is_new": False})


@require_permission("requisition.view")
def sr_detail(request, pk):
    sr = get_object_or_404(StoreRequisition.objects.select_related("created_by", "decided_by", "closed_by"), pk=pk)
    ensure_can(request.user, "requisition.view", sr)
    return render(
        request,
        "requisitions/sr_detail.html",
        {
            "sr": sr,
            "lines": sr.lines.select_related("product"),
            "issues": sr.issues.select_related("issued_by").prefetch_related("lines"),
            "timeline": ActivityLog.objects.filter(entity_type="StoreRequisition", entity_id=str(sr.pk)).order_by(
                "created_at"
            ),
            "actions": services.allowed_actions(request.user, sr),
            "is_own": sr.created_by_id == request.user.pk,
            "can_view_issues": can(request.user, "requisition.view_all"),
        },
    )


def _run(request, pk, action, *, needs_reason=False, success=""):
    sr = get_object_or_404(StoreRequisition, pk=pk)
    ensure_can(request.user, services.TRANSITIONS[action][2], sr)
    kwargs = {"actor": request.user, "sr": sr, "request": request}
    if needs_reason:
        form = ReasonForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Please give a reason.")
            return redirect("requisitions:sr_detail", pk=sr.pk)
        kwargs["reason"] = form.cleaned_data["reason"]
    try:
        getattr(services, f"{action}_requisition")(**kwargs)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, success.format(sr=sr))
    return redirect("requisitions:sr_detail", pk=sr.pk)


@require_POST
@require_permission("requisition.submit")
def sr_submit(request, pk):
    return _run(request, pk, "submit", success="{sr} submitted for approval.")


@require_POST
@require_permission("requisition.approve")
def sr_approve(request, pk):
    return _run(request, pk, "approve", success="{sr} approved. The store can now issue the items.")


@require_POST
@require_permission("requisition.approve")
def sr_reject(request, pk):
    return _run(request, pk, "reject", needs_reason=True, success="{sr} rejected.")


@require_POST
@require_permission("requisition.edit_draft")
def sr_revise(request, pk):
    return _run(request, pk, "revise", success="{sr} reopened as a draft.")


@require_POST
@require_permission("requisition.cancel")
def sr_cancel(request, pk):
    return _run(request, pk, "cancel", needs_reason=True, success="{sr} cancelled.")


@require_POST
@require_permission("requisition.close")
def sr_close(request, pk):
    return _run(
        request, pk, "close", needs_reason=True, success="{sr} closed. Remaining quantities will not be issued."
    )


@require_POST
@require_permission("requisition.edit_draft")
def sr_delete(request, pk):
    sr = get_object_or_404(StoreRequisition, pk=pk)
    ensure_can(request.user, "requisition.edit_draft", sr)
    label = str(sr)
    try:
        services.delete_draft(actor=request.user, sr=sr, request=request)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return redirect("requisitions:sr_detail", pk=sr.pk)
    messages.success(request, f"Draft {label} deleted.")
    return redirect("requisitions:sr_list")


@require_permission("requisition.issue")
def issue_create(request, pk):
    sr = get_object_or_404(StoreRequisition.objects.select_related("created_by"), pk=pk)
    ensure_can(request.user, "requisition.issue", sr)
    if sr.status not in ISSUABLE_STATUSES:
        messages.error(request, f"{sr} is {sr.get_status_display().lower()}; nothing can be issued against it.")
        return redirect("requisitions:sr_detail", pk=sr.pk)
    form = IssueForm(request.POST or None, sr=sr)
    if request.method == "POST" and form.is_valid():
        try:
            issue = services.issue_against_requisition(
                actor=request.user,
                sr=sr,
                quantities=form.quantities(),
                issued_date=form.cleaned_data["issued_date"],
                remarks=form.cleaned_data["remarks"],
                request=request,
            )
        except BusinessRuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{issue} posted: stock reduced for {issue.lines.count()} item(s).")
            return redirect("requisitions:issue_detail", pk=issue.pk)
    return render(request, "requisitions/issue_form.html", {"sr": sr, "form": form})


@require_permission("requisition.view_all")
def issue_list(request):
    q = (request.GET.get("q") or "").strip()[:100]
    issues = (
        StoreIssue.objects.select_related("requisition__created_by", "issued_by")
        .annotate(units=Sum("lines__quantity"), line_count=Count("lines"))
        .order_by("-created_at", "-id")
    )
    if q:
        issues = issues.filter(
            Q(issue_number__icontains=q)
            | Q(requisition__sr_number__icontains=q)
            | Q(requisition__department__icontains=q)
        )
    return render(request, "requisitions/issue_list.html", {"page": paginate(request, issues), "q": q})


@require_permission("requisition.view_all")
def issue_detail(request, pk):
    issue = get_object_or_404(StoreIssue.objects.select_related("requisition__created_by", "issued_by"), pk=pk)
    lines = issue.lines.select_related("requisition_line__product", "stock_movement")
    return render(request, "requisitions/issue_detail.html", {"issue": issue, "lines": lines})
