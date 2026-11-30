"""IT Support rules.

* Every employee may raise tickets (`support.view`) and sees only their own; another person's ticket is
  "not found" for them, so its existence is not revealed.
* IT (`support.manage`) sees all tickets, assigns them to an IT person, starts and resolves them
  (a resolution text is required).
* The requester closes a resolved ticket, or reopens it with a reason.
* Comments: the requester on their own ticket and IT on any ticket, never on a closed ticket.
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from apps.accounts.permissions import can, ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError
from apps.core.numbering import assign_number

from .models import OPEN_STATUSES, Ticket, TicketComment, TicketStatus

S = TicketStatus


def visible_tickets(user):
    ensure_can(user, "support.view")
    tickets = Ticket.objects.select_related("requester", "assignee")
    return tickets if can(user, "support.manage") else tickets.filter(requester=user)


def get_ticket(user, pk) -> Ticket:
    """A ticket the user may see, else 404 (another person's ticket does not 'exist' for them)."""
    try:
        return visible_tickets(user).get(pk=pk)
    except Ticket.DoesNotExist as exc:
        raise Http404 from exc


def it_staff():
    """People who can take tickets: active users with support.manage."""
    return [
        u for u in get_user_model().objects.filter(is_active=True).order_by("full_name") if can(u, "support.manage")
    ]


def _lock(ticket) -> Ticket:
    return Ticket.objects.select_for_update().get(pk=ticket.pk)


def _move(actor, ticket, to, request, **changes):
    old = ticket.status
    ticket.status = to
    ticket.save()
    log_activity(
        actor=actor, action=Action.UPDATE, entity=ticket, changes={"status": [old, to], **changes}, request=request
    )
    return ticket


@transaction.atomic
def raise_ticket(*, actor, title, description, category, priority, request=None) -> Ticket:
    ensure_can(actor, "support.view")
    if not (title or "").strip() or not (description or "").strip():
        raise BusinessRuleError("Give a title and describe the problem.")
    ticket = Ticket.objects.create(
        title=title.strip(), description=description.strip(), category=category, priority=priority, requester=actor
    )
    assign_number(ticket, "number", "TKT")
    log_activity(actor=actor, action=Action.CREATE, entity=ticket, request=request)
    return ticket


@transaction.atomic
def assign_ticket(*, actor, ticket, assignee, request=None) -> Ticket:
    ensure_can(actor, "support.manage")
    ticket = _lock(ticket)
    if ticket.status not in OPEN_STATUSES:
        raise BusinessRuleError(f"{ticket} is {ticket.get_status_display().lower()}; reopen it first.")
    if not (assignee.is_active and can(assignee, "support.manage")):
        raise BusinessRuleError(f"{assignee.full_name} is not in IT support.")
    old = getattr(ticket.assignee, "employee_id", "—")
    ticket.assignee = assignee
    to = S.ASSIGNED if ticket.status == S.OPEN else ticket.status
    return _move(actor, ticket, to, request, assignee=[old, assignee.employee_id])


@transaction.atomic
def start_work(*, actor, ticket, request=None) -> Ticket:
    ensure_can(actor, "support.manage")
    ticket = _lock(ticket)
    if ticket.status != S.ASSIGNED:
        raise BusinessRuleError("Only an assigned ticket can be started.")
    return _move(actor, ticket, S.IN_PROGRESS, request)


@transaction.atomic
def resolve_ticket(*, actor, ticket, resolution, request=None) -> Ticket:
    ensure_can(actor, "support.manage")
    ticket = _lock(ticket)
    if ticket.status not in OPEN_STATUSES:
        raise BusinessRuleError(f"{ticket} is {ticket.get_status_display().lower()}.")
    if not (resolution or "").strip():
        raise BusinessRuleError("Describe how the problem was solved.")
    ticket.resolution, ticket.resolved_at = resolution.strip(), timezone.now()
    if ticket.assignee_id is None:
        ticket.assignee = actor
    return _move(actor, ticket, S.RESOLVED, request)


@transaction.atomic
def close_ticket(*, actor, ticket, request=None) -> Ticket:
    ticket = _lock(ticket)
    if ticket.requester_id != actor.pk:
        raise BusinessRuleError("Only the person who raised the ticket can close it.")
    if ticket.status != S.RESOLVED:
        raise BusinessRuleError("Only a resolved ticket can be closed.")
    return _move(actor, ticket, S.CLOSED, request)


@transaction.atomic
def reopen_ticket(*, actor, ticket, reason, request=None) -> Ticket:
    ticket = _lock(ticket)
    if ticket.requester_id != actor.pk:
        raise BusinessRuleError("Only the person who raised the ticket can reopen it.")
    if ticket.status != S.RESOLVED:
        raise BusinessRuleError("Only a resolved ticket can be reopened.")
    if not (reason or "").strip():
        raise BusinessRuleError("Say why the problem is not solved.")
    TicketComment.objects.create(ticket=ticket, author=actor, body=f"Reopened: {reason.strip()}")
    ticket.resolution, ticket.resolved_at = "", None
    to = S.ASSIGNED if ticket.assignee_id else S.OPEN
    return _move(actor, ticket, to, request)


@transaction.atomic
def add_comment(*, actor, ticket, body, request=None) -> TicketComment:
    ticket = _lock(ticket)
    if ticket.requester_id != actor.pk and not can(actor, "support.manage"):
        raise Http404
    if ticket.status == S.CLOSED:
        raise BusinessRuleError(f"{ticket} is closed; raise a new ticket instead.")
    if not (body or "").strip():
        raise BusinessRuleError("The comment is empty.")
    comment = TicketComment.objects.create(ticket=ticket, author=actor, body=body.strip())
    Ticket.objects.filter(pk=ticket.pk).update(updated_at=timezone.now())
    return comment
