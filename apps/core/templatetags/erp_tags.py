from decimal import Decimal, InvalidOperation

from django import template
from django.utils.html import format_html, format_html_join

from apps.accounts.permissions import can as _can
from apps.core.pagination import PAGE_SIZES

register = template.Library()


@register.simple_tag(takes_context=True)
def can(context, action, obj=None):
    """Usage: {% can "user.view" as allowed %}{% if allowed %}...{% endif %}

    Only for showing/hiding UI. The server enforces permissions in every view.
    """
    request = context.get("request")
    return bool(request and _can(request.user, action, obj))


@register.simple_tag(takes_context=True)
def query_transform(context, **kwargs):
    """Rebuild the current query string with some values replaced (used by pagination links)."""
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            query.pop(key, None)
        else:
            query[key] = value
    return query.urlencode()


@register.filter
def initials(full_name: str) -> str:
    """'Rahim Uddin' -> 'RU' (used for the avatar in the sidebar)."""
    parts = [p for p in (full_name or "").split() if p]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


@register.simple_tag(takes_context=True)
def sort_th(context, label, key, css_class=""):
    """A table header that sorts the list by `key` (click again to reverse)."""
    current = context.get("sort", "")
    query = context["request"].GET.copy()
    query.pop("page", None)
    if current == key:
        query["sort"], icon = f"-{key}", "bi-caret-up-fill"
    elif current == f"-{key}":
        query["sort"], icon = key, "bi-caret-down-fill"
    else:
        query["sort"], icon = key, ""
    icon_html = format_html('<i class="bi {} ms-1" aria-hidden="true"></i>', icon) if icon else ""
    return format_html(
        '<th class="{}"><a class="sort-link" href="?{}">{}{}</a></th>', css_class, query.urlencode(), label, icon_html
    )


@register.filter
def money(value):
    """1234.5 -> '৳ 1,234.50' (Bangladeshi taka)."""
    if value in (None, ""):
        return "—"
    try:
        return f"৳ {Decimal(value):,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return "—"


# One semantic palette for every module (docs/Enterprise_Upgrade_Plan.md §3.5).
STATUS_TONES = {
    "success": {
        "ACTIVE",
        "APPROVED",
        "RECEIVED",
        "ISSUED",
        "POSTED",
        "DELIVERED",
        "COMPLETED",
        "RESOLVED",
        "OK",
        "RECEIPT",
        "PAID",
        "DECIDED",
        "CONFIRMED",
    },
    "warning": {
        "SUBMITTED",
        "PENDING",
        "PARTIALLY_RECEIVED",
        "PARTIALLY_ISSUED",
        "PARTIALLY_DISPATCHED",
        "IN_TRANSIT",
        "IN_PROGRESS",
        "LOW",
        "LOCKED",
        "ADJUSTMENT_OUT",
        "TRANSFER_OUT",
        "MUST_CHANGE_PASSWORD",
        "ON_LEAVE",
        "PARTIALLY_PAID",
        "UNPAID",
    },
    "danger": {"REJECTED", "FAILED", "OVERDUE", "OUT", "CRITICAL", "TERMINATED"},
    "neutral": {"DRAFT", "INACTIVE", "CANCELLED", "CLOSED", "REVERSED", "ON_HOLD", "RESIGNED"},
    "info": {"ASSIGNED", "PLANNED", "DISPATCHED", "OPEN", "ORDERED", "BOOKED", "ISSUE", "ADJUSTMENT_IN", "TRANSFER_IN"},
}
_TONE_BY_STATUS = {status: tone for tone, statuses in STATUS_TONES.items() for status in statuses}


def status_tone(status) -> str:
    return _TONE_BY_STATUS.get(str(status or "").upper(), "neutral")


@register.simple_tag
def status_badge(status, label=None):
    """Usage: {% status_badge po.status po.get_status_display %} — same colours in every module."""
    key = str(status or "").upper()
    text = label if label not in (None, "") else key.replace("_", " ").capitalize()
    return format_html('<span class="status-badge tone-{}" data-status="{}">{}</span>', status_tone(key), key, text)


@register.simple_tag(takes_context=True)
def hidden_query_inputs(context, *exclude):
    """Hidden inputs that keep the current filters when a small form (e.g. rows per page) is submitted."""
    request = context["request"]
    pairs = [(k, v) for k, values in request.GET.lists() if k not in exclude for v in values]
    return format_html_join("", '<input type="hidden" name="{}" value="{}">', pairs)


@register.simple_tag
def page_sizes():
    return PAGE_SIZES
