"""One screen and one CSV export for every registered report (apps/reports/definitions.py)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.accounts.permissions import can, ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.pagination import paginate

from .framework import REPORTS, Report, build_csv

# Query parameters that belong to the table, not to the report's filters.
TABLE_PARAMS = ("page", "per_page")


def _report_for(user, key: str) -> Report:
    report = REPORTS.get(key)
    if report is None:
        raise Http404
    ensure_can(user, report.permission)  # 403 for roles without this report
    return report


def _filter_data(request):
    data = request.GET.copy()
    for name in TABLE_PARAMS:
        data.pop(name, None)
    return data


@login_required
def report_view(request, key):
    report = _report_for(request.user, key)
    form, filters = report.bind_form(_filter_data(request))
    if filters is None:
        records, page, totals = [], None, []
    else:
        records = report.queryset(filters, request.user)
        page = paginate(request, records)
        totals = report.totals(records, filters, request.user)
    rows = [[(column, report.row(obj).get(column.key)) for column in report.columns] for obj in (page or [])]
    return render(
        request,
        "reports/report.html",
        {
            "report": report,
            "form": form,
            "page": page,
            "rows": rows,
            "totals": totals,
            "can_export": can(request.user, "report.export") and filters is not None,
            "export_query": _filter_data(request).urlencode(),
        },
    )


@login_required
def report_export(request, key):
    """CSV of the whole result (not just one page). Logged as an EXPORT in the activity log (FR-AUD)."""
    report = _report_for(request.user, key)
    ensure_can(request.user, "report.export")
    form, filters = report.bind_form(_filter_data(request))
    if filters is None:
        messages.error(request, "Correct the filters before exporting.")
        return redirect(f"{request.path.rsplit('export/', 1)[0]}?{_filter_data(request).urlencode()}")
    text, count = build_csv(report, report.queryset(filters, request.user))
    log_activity(
        actor=request.user,
        action=Action.EXPORT,
        entity_repr=f"Report: {report.title}",
        changes={"report": report.key, "rows": count, **report.filter_summary(filters)},
        request=request,
    )
    response = HttpResponse("\ufeff" + text, content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response["Content-Disposition"] = f'attachment; filename="{report.key}_{stamp}.csv"'
    return response


# Report groups shown as one menu (e.g. Reports → Inventory report).
CATEGORIES = {
    "inventory": ("Inventory reports", "bi-clipboard-data", "crimson"),
    "master": ("Master reports", "bi-collection", "teal"),
    "account": ("Account reports", "bi-calculator", "emerald"),
    "transport": ("Transport reports", "bi-bar-chart-steps", "cyan"),
}


@login_required
def category_view(request, category):
    title, icon, accent = CATEGORIES[category]
    reports = [r for r in REPORTS.values() if r.category == category and can(request.user, r.permission)]
    if not reports:
        raise PermissionDenied
    return render(
        request,
        "reports/category.html",
        {"title": title, "icon": icon, "accent": accent, "reports": reports},
    )
