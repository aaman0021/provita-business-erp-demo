"""Week 3 — IT Support: own tickets only, the desk workflow, resolution required, requester closes."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse

from apps.accounts.models import Role
from apps.core.exceptions import BusinessRuleError
from apps.support import services as svc
from apps.support.models import Ticket, TicketStatus


def _raise(user, title="Printer offline"):
    return svc.raise_ticket(
        actor=user,
        title=title,
        description="The printer in the store does not print.",
        category="HARDWARE",
        priority="HIGH",
    )


@pytest.mark.django_db
class TestTickets:
    def test_every_role_can_raise(self, make_employee):
        for role in Role.values:
            ticket = _raise(make_employee(role=role))
            assert ticket.number.startswith("TKT-") and ticket.status == TicketStatus.OPEN

    def test_requesters_see_only_their_own(self, make_employee, admin_emp):
        a, b = make_employee(role=Role.EMPLOYEE), make_employee(role=Role.MANAGER)
        mine, theirs = _raise(a), _raise(b)
        assert list(svc.visible_tickets(a)) == [mine]
        with pytest.raises(Http404):
            svc.get_ticket(a, theirs.pk)
        assert set(svc.visible_tickets(admin_emp)) == {mine, theirs}

    def test_full_workflow(self, staff_emp, admin_emp):
        ticket = _raise(staff_emp)
        svc.assign_ticket(actor=admin_emp, ticket=ticket, assignee=admin_emp)
        svc.start_work(actor=admin_emp, ticket=ticket)
        with pytest.raises(BusinessRuleError, match="Describe"):
            svc.resolve_ticket(actor=admin_emp, ticket=ticket, resolution=" ")
        svc.resolve_ticket(actor=admin_emp, ticket=ticket, resolution="Replaced the toner.")
        with pytest.raises(BusinessRuleError, match="raised the ticket"):
            svc.close_ticket(actor=admin_emp, ticket=ticket)
        svc.close_ticket(actor=staff_emp, ticket=ticket)
        ticket.refresh_from_db()
        assert ticket.status == TicketStatus.CLOSED and ticket.resolved_at is not None
        with pytest.raises(BusinessRuleError, match="closed"):
            svc.add_comment(actor=staff_emp, ticket=ticket, body="Thanks")

    def test_reopen_needs_reason_and_goes_back_to_the_assignee(self, staff_emp, admin_emp):
        ticket = _raise(staff_emp)
        svc.assign_ticket(actor=admin_emp, ticket=ticket, assignee=admin_emp)
        svc.resolve_ticket(actor=admin_emp, ticket=ticket, resolution="Restarted")
        with pytest.raises(BusinessRuleError, match="why"):
            svc.reopen_ticket(actor=staff_emp, ticket=ticket, reason="")
        svc.reopen_ticket(actor=staff_emp, ticket=ticket, reason="Still offline")
        ticket.refresh_from_db()
        assert ticket.status == TicketStatus.ASSIGNED and ticket.resolution == ""
        assert ticket.comments.get().body == "Reopened: Still offline"

    def test_only_it_works_tickets(self, staff_emp, manager_emp, admin_emp):
        ticket = _raise(staff_emp)
        for user in (staff_emp, manager_emp):
            with pytest.raises(PermissionDenied):
                svc.assign_ticket(actor=user, ticket=ticket, assignee=admin_emp)
            with pytest.raises(PermissionDenied):
                svc.resolve_ticket(actor=user, ticket=ticket, resolution="x")
        with pytest.raises(BusinessRuleError, match="not in IT"):
            svc.assign_ticket(actor=admin_emp, ticket=ticket, assignee=manager_emp)

    def test_others_cannot_comment(self, staff_emp, make_employee):
        ticket = _raise(staff_emp)
        with pytest.raises(Http404):
            svc.add_comment(actor=make_employee(role=Role.STAFF), ticket=ticket, body="me too")

    def test_resolved_needs_resolution_in_database(self, staff_emp):
        ticket = _raise(staff_emp)
        with pytest.raises(IntegrityError), transaction.atomic():
            Ticket.objects.filter(pk=ticket.pk).update(status=TicketStatus.RESOLVED)


@pytest.mark.django_db
class TestScreens:
    def test_raise_and_follow_through_the_screens(self, client_for, make_employee, admin_emp):
        employee = make_employee(role=Role.EMPLOYEE)
        r = client_for(employee).post(
            reverse("support:ticket_create"),
            {
                "title": "Cannot log in",
                "category": "ACCOUNT",
                "priority": "URGENT",
                "description": "Locked out since morning",
            },
        )
        ticket = Ticket.objects.get()
        assert r.status_code == 302 and ticket.requester == employee
        admin = client_for(admin_emp)
        assert "Cannot log in" in admin.get(reverse("support:ticket_desk")).content.decode()
        admin.post(reverse("support:ticket_assign", args=[ticket.pk]), {"assignee": admin_emp.pk})
        admin.post(reverse("support:ticket_resolve", args=[ticket.pk]), {"resolution": "Unlocked the account"})
        client_for(employee).post(reverse("support:ticket_close", args=[ticket.pk]))
        ticket.refresh_from_db()
        assert ticket.status == TicketStatus.CLOSED

    def test_other_peoples_tickets_are_not_found(self, client_for, staff_emp, make_employee):
        ticket = _raise(staff_emp)
        other = client_for(make_employee(role=Role.STAFF))
        assert other.get(reverse("support:ticket_detail", args=[ticket.pk])).status_code == 404
        assert ticket.title not in other.get(reverse("support:my_tickets")).content.decode()

    def test_desk_is_for_it_only(self, client_for, manager_emp):
        assert client_for(manager_emp).get(reverse("support:ticket_desk")).status_code == 403
