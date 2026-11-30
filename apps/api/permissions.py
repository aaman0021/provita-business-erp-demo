"""API permissions reuse the web permission map (doc 03 §3.8): same action codes, same roles.

Each view lists the action code needed for each of its actions in `required_permissions`, e.g.
{"list": "product.view", "create": "purchase.create"}. An action missing from the map is refused
(default deny). Object rules (ownership, no self-approval) are checked again inside the services.
"""

from rest_framework.permissions import BasePermission

from apps.accounts.permissions import can


class HasAction(BasePermission):
    message = "Your role is not allowed to do this."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method not in view.allowed_methods:
            return True  # no handler exists: let DRF answer 405 Method Not Allowed (nothing can run)
        action = getattr(view, "action", None) or request.method.lower()
        code = getattr(view, "required_permissions", {}).get(action)
        return bool(code) and can(request.user, code)
