"""Administration module overview (moved from the main dashboard, decision D11)."""

from django.db.models import Count, Q

from apps.accounts.permissions import can
from apps.core.registry import overview_section

from .models import WORKING_STATUSES, Department, Employee, EmploymentStatus, Role, User


@overview_section("administration", order=5)
def people_summary(request):
    if not can(request.user, "employee.view"):
        return None
    stats = Employee.objects.aggregate(
        working=Count("id", filter=Q(status__in=WORKING_STATUSES)),
        on_leave=Count("id", filter=Q(status=EmploymentStatus.ON_LEAVE)),
        without_login=Count("id", filter=Q(status__in=WORKING_STATUSES, user_account__isnull=True)),
    )
    stats["departments"] = Department.objects.filter(is_active=True).count()
    return {"title": "People", "template": "overview/people.html", "context": stats}


@overview_section("administration", order=10)
def employee_summary(request):
    if not can(request.user, "user.view"):
        return None
    stats = User.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(is_active=True)),
        admins=Count("id", filter=Q(is_active=True, role=Role.ADMIN)),
        managers=Count("id", filter=Q(is_active=True, role=Role.MANAGER)),
        staff=Count("id", filter=Q(is_active=True, role=Role.STAFF)),
    )
    return {"title": "User accounts", "template": "overview/administration.html", "context": stats}
