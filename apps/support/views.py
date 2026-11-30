"""IT Support screens. Requesters only ever see their own tickets (404 otherwise); IT sees all."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can, require_permission
from apps.audit.models import ActivityLog
from apps.core.exceptions import BusinessRuleError
from apps.core.forms import BootstrapFormMixin
from apps.core.pagination import paginate

from . import services as svc
from .models import OPEN_STATUSES, Category, Priority, TicketStatus


class TicketForm(BootstrapFormMixin, forms.Form):
    title = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"placeholder": "Short summary"}))
    category = forms.ChoiceField(choices=Category.choices)
    priority = forms.ChoiceField(choices=Priority.choices, initial=Priority.MEDIUM)
    description = forms.CharField(
        max_length=4000, widget=forms.Textarea(attrs={"rows": 6, "placeholder": "What happened, where, since when?"})
    )


def _run(request, action, success, **kwargs):
    try:
        result = action(actor=request.user, request=request, **kwargs)
    except BusinessRuleError as exc:
        messages.error(request, str(exc))
        return None
    if success:
        messages.success(request, success.format(result=result))
    return result


def _list(request, *, desk):
    tickets = svc.visible_tickets(request.user)
    if not desk:
        tickets = tickets.filter(requester=request.user)
    status = request.GET.get("status", "open")
    if status == "open":
        tickets = tickets.filter(status__in=OPEN_STATUSES)
    elif status in TicketStatus.values:
        tickets = tickets.filter(status=status)
    if q := (request.GET.get("q") or "").strip():
        tickets = tickets.filter(Q(number__icontains=q) | Q(title__icontains=q))
    counts = dict(
        svc.visible_tickets(request.user).values_list("status").annotate(n=Count("id")).values_list("status", "n")
    )
    return render(
        request,
        "support/ticket_list.html",
        {
            "page": paginate(request, tickets.annotate(comment_count=Count("comments")).order_by("-created_at", "-id")),
            "desk": desk,
            "status": status,
            "q": q,
            "statuses": TicketStatus.choices,
            "open_count": sum(counts.get(s, 0) for s in OPEN_STATUSES),
        },
    )


@require_permission("support.view")
def my_tickets(request):
    return _list(request, desk=False)


@require_permission("support.manage")
def ticket_desk(request):
    return _list(request, desk=True)


@require_permission("support.view")
def ticket_create(request):
    form = TicketForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ticket = _run(request, svc.raise_ticket, "{result} raised. IT support will pick it up.", **form.cleaned_data)
        if ticket:
            return redirect("support:ticket_detail", pk=ticket.pk)
    return render(request, "support/ticket_form.html", {"form": form})


@require_permission("support.view")
def ticket_detail(request, pk):
    ticket = svc.get_ticket(request.user, pk)
    user = request.user
    manage = can(user, "support.manage")
    own = ticket.requester_id == user.pk
    return render(
        request,
        "support/ticket_detail.html",
        {
            "ticket": ticket,
            "comments": ticket.comments.select_related("author"),
            "manage": manage,
            "it_staff": svc.it_staff() if manage and ticket.status in OPEN_STATUSES else [],
            "can_start": manage and ticket.status == TicketStatus.ASSIGNED,
            "can_resolve": manage and ticket.status in OPEN_STATUSES,
            "can_close": own and ticket.status == TicketStatus.RESOLVED,
            "can_comment": ticket.status != TicketStatus.CLOSED,
            "timeline": ActivityLog.objects.filter(entity_type="Ticket", entity_id=str(ticket.pk)).order_by(
                "created_at"
            ),
        },
    )


def _act(request, pk, action, success, **extra):
    ticket = svc.get_ticket(request.user, pk)
    _run(request, action, success, ticket=ticket, **extra)
    return redirect("support:ticket_detail", pk=pk)


@require_POST
@require_permission("support.manage")
def ticket_assign(request, pk):
    assignee = get_user_model().objects.filter(pk=request.POST.get("assignee") or 0).first()
    if assignee is None:
        messages.error(request, "Choose who takes the ticket.")
        return redirect("support:ticket_detail", pk=pk)
    return _act(request, pk, svc.assign_ticket, "{result} assigned.", assignee=assignee)


@require_POST
@require_permission("support.manage")
def ticket_start(request, pk):
    return _act(request, pk, svc.start_work, "Work started on {result}.")


@require_POST
@require_permission("support.manage")
def ticket_resolve(request, pk):
    return _act(request, pk, svc.resolve_ticket, "{result} resolved.", resolution=request.POST.get("resolution", ""))


@require_POST
@require_permission("support.view")
def ticket_close(request, pk):
    return _act(request, pk, svc.close_ticket, "{result} closed. Thank you.")


@require_POST
@require_permission("support.view")
def ticket_reopen(request, pk):
    return _act(request, pk, svc.reopen_ticket, "{result} reopened.", reason=request.POST.get("reason", ""))


@require_POST
@require_permission("support.view")
def ticket_comment(request, pk):
    return _act(request, pk, svc.add_comment, "", body=request.POST.get("body", ""))
