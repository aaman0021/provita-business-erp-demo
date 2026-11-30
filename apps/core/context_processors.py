from django.conf import settings
from django.utils.functional import SimpleLazyObject

from .navigation import build_nav


def _active_nav(request) -> str:
    """Which module (or "dashboard") the current page belongs to."""
    match = getattr(request, "resolver_match", None)
    if match is None:
        return ""
    if match.view_name == "core:module":
        return match.kwargs.get("key", "")
    if match.view_name == "core:dashboard":
        return "dashboard"
    if match.namespace == "accounts" and (match.url_name or "").startswith("employee"):
        return "administration"
    if match.namespace in ("catalog", "suppliers"):
        return "masters"
    if match.namespace in ("inventory", "requisitions"):
        return "inventory"
    if match.namespace == "purchasing":
        return "procurement"
    if match.namespace == "accounts" and (match.url_name or "").startswith(
        ("hr_", "department", "designation", "role", "permission", "directory")
    ):
        return "administration"
    if match.namespace == "reports":
        return "administration" if (match.url_name or "").startswith("activity") else "reports"
    return ""


def site(request):
    user = getattr(request, "user", None)
    active = _active_nav(request)
    return {
        "SITE_NAME": settings.SITE_NAME,
        "COMPANY_NAME": settings.COMPANY_NAME,
        "PROJECT_NAME": settings.PROJECT_NAME,
        "active_nav": active,
        # Lazy: only built when a template actually renders the sidebar.
        "nav_tree": SimpleLazyObject(lambda: build_nav(user, request.path, active)),
    }
