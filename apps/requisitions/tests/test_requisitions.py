"""Store requisitions (WF-8): state machine, approval and issuing rules, screens."""

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import Action, ActivityLog
from apps.catalog.models import Product
from apps.core.exceptions import BusinessRuleError
from apps.inventory.models import MovementType, Reason, StockMovement
from apps.inventory.services import InsufficientStockError, adjust_stock, check_stock_integrity
from apps.requisitions import services
from apps.requisitions.models import SRStatus, StoreIssue, StoreRequisition
from apps.requisitions.services import TRANSITIONS, InvalidTransitionError

S = SRStatus


@pytest.fixture
def stocked(make_product, owner):
    def _make(qty=100, **extra):
        product = make_product(**extra)
        adjust_stock(actor=owner, product=product, direction="IN", quantity=qty, reason=Reason.OPENING_BALANCE)
        product.refresh_from_db()
        return product

    return _make


@pytest.fixture
def make_sr(stocked):
    def _make(requester, *, items=None, steps=(), approver=None):
        items = items or [(stocked(), 10)]
        sr = services.create_requisition(
            actor=requester,
            department="Production",
            purpose="Batch B-1",
            lines=[{"product": p, "quantity": q} for p, q in items],
        )
        for step in steps:
            if step == "submit":
                services.submit_requisition(actor=requester, sr=sr)
            elif step == "approve":
                services.approve_requisition(actor=approver, sr=sr)
        sr.refresh_from_db()
        return sr

    return _make


def run_action(action, actor, sr):
    if action == "edit":
        line = sr.lines.select_related("product").first()
        return services.update_requisition(
            actor=actor, sr=sr, department="X", purpose="Y", lines=[{"product": line.product, "quantity": 1}]
        )
    if action == "delete":
        return services.delete_draft(actor=actor, sr=sr)
    if action == "issue":
        return services.issue_against_requisition(
            actor=actor, sr=sr, quantities={sr.lines.first().pk: 1}, issued_date=timezone.localdate()
        )
    if action in ("reject", "cancel", "close"):
        return getattr(services, f"{action}_requisition")(actor=actor, sr=sr, reason="Test")
    return getattr(services, f"{action}_requisition")(actor=actor, sr=sr)


@pytest.mark.django_db
@pytest.mark.parametrize("state", list(S.values))
@pytest.mark.parametrize("action", list(TRANSITIONS))
def test_state_transition_table(admin_emp, make_sr, state, action):
    """Each of the 9 actions from each of the 8 states (72 cases)."""
    sr = make_sr(admin_emp)
    StoreRequisition.objects.filter(pk=sr.pk).update(status=state)
    sr.refresh_from_db()
    allowed_from, to_state, _ = TRANSITIONS[action]
    if state in allowed_from:
        run_action(action, admin_emp, sr)
        if action == "delete":
            assert not StoreRequisition.objects.filter(pk=sr.pk).exists()
            return
        sr.refresh_from_db()
        if action == "issue":
            assert sr.status == S.PARTIALLY_ISSUED
        elif to_state is not None:
            assert sr.status == to_state
    else:
        with pytest.raises(InvalidTransitionError):
            run_action(action, admin_emp, sr)
        sr.refresh_from_db()
        assert sr.status == state


@pytest.mark.django_db
class TestRules:
    def test_sr_number_and_draft(self, staff_emp, make_sr):
        sr = make_sr(staff_emp)
        assert sr.sr_number == f"SR-{timezone.localdate().year}-{sr.pk:05d}" and sr.status == S.DRAFT

    def test_empty_duplicate_and_inactive_items_rejected(self, staff_emp, stocked, make_product):
        p = stocked()
        with pytest.raises(BusinessRuleError):
            services.create_requisition(actor=staff_emp, department="D", purpose="P", lines=[])
        with pytest.raises(BusinessRuleError, match="more than once"):
            services.create_requisition(
                actor=staff_emp,
                department="D",
                purpose="P",
                lines=[{"product": p, "quantity": 1}, {"product": p, "quantity": 2}],
            )
        with pytest.raises(BusinessRuleError, match="inactive"):
            services.create_requisition(
                actor=staff_emp,
                department="D",
                purpose="P",
                lines=[{"product": make_product(is_active=False), "quantity": 1}],
            )

    def test_manager_cannot_approve_own_requisition(self, manager_emp, make_sr):
        sr = make_sr(manager_emp, steps=["submit"])
        with pytest.raises(PermissionDenied):
            services.approve_requisition(actor=manager_emp, sr=sr)

    def test_staff_cannot_approve(self, staff_emp, make_employee, make_sr):
        sr = make_sr(make_employee(), steps=["submit"])
        with pytest.raises(PermissionDenied):
            services.approve_requisition(actor=staff_emp, sr=sr)

    def test_requester_cannot_issue_own_requisition(self, staff_emp, manager_emp, make_sr):
        """Separation of duties: the person who asked is not the person who hands out."""
        sr = make_sr(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        with pytest.raises(PermissionDenied):
            services.issue_against_requisition(
                actor=staff_emp, sr=sr, quantities={sr.lines.first().pk: 1}, issued_date=timezone.localdate()
            )

    def test_store_staff_issues_and_stock_goes_down(self, staff_emp, make_employee, manager_emp, make_sr, stocked):
        storekeeper = make_employee()
        a, b = stocked(qty=50), stocked(qty=20)
        sr = make_sr(staff_emp, items=[(a, 30), (b, 5)], steps=["submit", "approve"], approver=manager_emp)
        line_a, line_b = sr.lines.all()
        issue = services.issue_against_requisition(
            actor=storekeeper, sr=sr, quantities={line_a.pk: 30, line_b.pk: 5}, issued_date=timezone.localdate()
        )
        sr.refresh_from_db()
        assert sr.status == S.ISSUED and issue.issue_number.startswith("SI-")
        assert Product.objects.get(pk=a.pk).quantity_on_hand == 20
        assert Product.objects.get(pk=b.pk).quantity_on_hand == 15
        movements = StockMovement.objects.filter(movement_type=MovementType.ISSUE)
        assert movements.count() == 2 and all(sr.sr_number in m.note for m in movements)
        assert check_stock_integrity() == []

    def test_partial_issue_then_close(self, staff_emp, make_employee, manager_emp, make_sr, stocked):
        storekeeper = make_employee()
        sr = make_sr(staff_emp, items=[(stocked(qty=100), 40)], steps=["submit", "approve"], approver=manager_emp)
        line = sr.lines.get()
        services.issue_against_requisition(
            actor=storekeeper, sr=sr, quantities={line.pk: 15}, issued_date=timezone.localdate()
        )
        sr.refresh_from_db()
        assert sr.status == S.PARTIALLY_ISSUED
        with pytest.raises(InvalidTransitionError):
            services.cancel_requisition(actor=manager_emp, sr=sr, reason="x")
        services.close_requisition(actor=manager_emp, sr=sr, reason="Rest no longer needed")
        sr.refresh_from_db()
        assert sr.status == S.CLOSED

    def test_issue_more_than_in_store_rolls_back(self, staff_emp, make_employee, manager_emp, make_sr, stocked):
        """You may request more than is in store, but you cannot issue more than is there."""
        storekeeper = make_employee()
        plenty, scarce = stocked(qty=100), stocked(qty=3)
        sr = make_sr(staff_emp, items=[(plenty, 10), (scarce, 10)], steps=["submit", "approve"], approver=manager_emp)
        l1, l2 = sr.lines.all()
        with pytest.raises(InsufficientStockError):
            services.issue_against_requisition(
                actor=storekeeper, sr=sr, quantities={l1.pk: 10, l2.pk: 10}, issued_date=timezone.localdate()
            )
        assert not StoreIssue.objects.exists()
        assert Product.objects.get(pk=plenty.pk).quantity_on_hand == 100  # first line rolled back too
        assert all(line.quantity_issued == 0 for line in sr.lines.all())

    def test_issue_more_than_requested_rejected(self, staff_emp, make_employee, manager_emp, make_sr):
        sr = make_sr(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        with pytest.raises(BusinessRuleError, match="still requested"):
            services.issue_against_requisition(
                actor=make_employee(), sr=sr, quantities={sr.lines.first().pk: 11}, issued_date=timezone.localdate()
            )

    def test_reject_revise_resubmit_and_log(self, staff_emp, manager_emp, make_sr):
        sr = make_sr(staff_emp, steps=["submit"])
        services.reject_requisition(actor=manager_emp, sr=sr, reason="Use the old stock first")
        services.revise_requisition(actor=staff_emp, sr=sr)
        services.submit_requisition(actor=staff_emp, sr=sr)
        actions = list(
            ActivityLog.objects.filter(entity_type="StoreRequisition", entity_id=str(sr.pk))
            .order_by("id")
            .values_list("action", flat=True)
        )
        assert actions == [Action.CREATE, Action.SR_SUBMIT, Action.SR_REJECT, Action.SR_REVISE, Action.SR_SUBMIT]

    def test_requester_can_cancel_own_but_not_others(self, staff_emp, make_employee, make_sr):
        own = make_sr(staff_emp, steps=["submit"])
        services.cancel_requisition(actor=staff_emp, sr=own, reason="Not needed")
        other = make_sr(make_employee(), steps=["submit"])
        with pytest.raises(PermissionDenied):
            services.cancel_requisition(actor=staff_emp, sr=other, reason="x")


def sr_post_data(items, **header):
    data = {
        "department": "Production",
        "purpose": "Batch B-9",
        "required_date": "",
        "lines-TOTAL_FORMS": str(len(items)),
        "lines-INITIAL_FORMS": "0",
        "lines-MIN_NUM_FORMS": "1",
        "lines-MAX_NUM_FORMS": "1000",
    }
    for i, (product, qty) in enumerate(items):
        data.update({f"lines-{i}-product": product.pk, f"lines-{i}-quantity": qty, f"lines-{i}-remarks": ""})
    data.update(header)
    return data


@pytest.mark.django_db
class TestScreens:
    @pytest.mark.smoke
    def test_create_requisition_screen(self, client_for, staff_emp, stocked):
        response = client_for(staff_emp).post(reverse("requisitions:sr_create"), sr_post_data([(stocked(), "4")]))
        sr = StoreRequisition.objects.get()
        assert response.url == reverse("requisitions:sr_detail", args=[sr.pk])
        assert sr.created_by == staff_emp and sr.lines.get().quantity_requested == 4

    def test_past_needed_by_date_rejected(self, client_for, staff_emp, stocked):
        yesterday = (timezone.localdate() - timezone.timedelta(days=1)).isoformat()
        response = client_for(staff_emp).post(
            reverse("requisitions:sr_create"), sr_post_data([(stocked(), "1")], required_date=yesterday)
        )
        assert "cannot be in the past" in response.content.decode()

    def test_issue_screen_by_storekeeper(self, client_for, staff_emp, make_employee, manager_emp, make_sr):
        sr = make_sr(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        line = sr.lines.get()
        response = client_for(make_employee()).post(
            reverse("requisitions:issue_create", args=[sr.pk]),
            {"issued_date": timezone.localdate().isoformat(), f"qty_{line.pk}": "10", "remarks": ""},
        )
        issue = StoreIssue.objects.get()
        assert response.url == reverse("requisitions:issue_detail", args=[issue.pk])

    def test_requester_gets_403_on_issue_screen(self, client_for, staff_emp, manager_emp, make_sr):
        sr = make_sr(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        assert client_for(staff_emp).get(reverse("requisitions:issue_create", args=[sr.pk])).status_code == 403

    def test_approval_and_to_issue_lists(self, client_for, staff_emp, manager_emp, make_employee, make_sr):
        submitted = make_sr(staff_emp, steps=["submit"])
        approved = make_sr(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        html = client_for(manager_emp).get(reverse("requisitions:sr_approvals")).content.decode()
        assert submitted.sr_number in html and approved.sr_number not in html
        html = client_for(make_employee()).get(reverse("requisitions:sr_to_issue")).content.decode()
        assert approved.sr_number in html and submitted.sr_number not in html

    def test_only_mine_filter(self, client_for, staff_emp, make_employee, make_sr):
        mine = make_sr(staff_emp)
        theirs = make_sr(make_employee())
        html = client_for(staff_emp).get(reverse("requisitions:sr_list"), {"mine": "on"}).content.decode()
        assert mine.sr_number in html and theirs.sr_number not in html
