"""Shell views: the module launcher (main dashboard), module landing pages and error pages.

The main dashboard is a launcher only (decision D11): it shows the modules the user may open and
nothing else. Each module's landing page shows that module's own overview sections, contributed by
the business apps through apps/core/registry.py — so this file imports no business app.
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render

from apps.accounts.permissions import ensure_can, require_permission

from .modules import MODULES_BY_KEY, all_menus_for, module_visible, modules_for
from .registry import overview_sections


@require_permission("dashboard.view")
def dashboard(request):
    return render(request, "core/dashboard.html", {"modules": modules_for(request.user)})


@require_permission("dashboard.view")
def module_dashboard(request, key):
    module = MODULES_BY_KEY.get(key)
    if module is None:
        raise Http404("Unknown module")
    ensure_can(request.user, module.permission)
    if not module_visible(request.user, module):
        raise PermissionDenied  # the role may open the module, but none of its menus
    return render(
        request,
        "core/module.html",
        {
            "module": module,
            "menus": all_menus_for(request.user, module),
            "sections": overview_sections(module.key, request),
        },
    )


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)
