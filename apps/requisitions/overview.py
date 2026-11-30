"""Store-requisition section of the Inventory overview, and sidebar badges."""

from django.db.models import Count, Q

from apps.accounts.permissions import can
from apps.core.registry import badge_provider, overview_section

from .models import ISSUABLE_STATUSES, SRStatus, StoreRequisition

OPEN_FOR_REQUESTER = [SRStatus.DRAFT, SRStatus.SUBMITTED, SRStatus.APPROVED, SRStatus.PARTIALLY_ISSUED]


@overview_section("inventory", order=20)
def requisition_summary(request):
    if not can(request.user, "requisition.view"):
        return None
    requisitions = StoreRequisition.objects.all()
    if not can(request.user, "requisition.view_all"):
        requisitions = requisitions.filter(created_by=request.user)
    stats = requisitions.aggregate(
        to_approve=Count("id", filter=Q(status=SRStatus.SUBMITTED)),
        to_issue=Count("id", filter=Q(status__in=ISSUABLE_STATUSES)),
        mine_open=Count("id", filter=Q(created_by=request.user, status__in=OPEN_FOR_REQUESTER)),
    )
    stats["can_approve"] = can(request.user, "requisition.approve")
    stats["store_view"] = can(request.user, "requisition.view_all")
    return {"title": "Store requisitions", "template": "overview/requisitions.html", "context": stats}


@badge_provider
def requisition_badges(user):
    if not can(user, "requisition.view"):
        return {}
    by_status = dict(StoreRequisition.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    counts = {}
    if can(user, "requisition.approve"):
        counts["requisitions:sr_approvals"] = by_status.get(SRStatus.SUBMITTED, 0)
    if can(user, "requisition.issue"):
        counts["requisitions:sr_to_issue"] = sum(by_status.get(s, 0) for s in ISSUABLE_STATUSES)
    # The "Store requisitions" menu shows the work waiting for this user (approve and/or issue).
    counts["requisitions:sr_list"] = sum(counts.values())
    return counts
