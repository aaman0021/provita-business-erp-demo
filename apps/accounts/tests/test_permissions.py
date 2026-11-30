"""Unit tests for the central permission map (doc 03)."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser

from apps.accounts.models import Role
from apps.accounts.permissions import ADMIN_ONLY, PERMISSIONS, can

USER_ACTIONS = [
    "user.view",
    "user.create",
    "user.update",
    "user.change_role",
    "user.deactivate",
    "user.reset_password",
]


@pytest.mark.django_db
class TestCan:
    @pytest.mark.parametrize("action", USER_ACTIONS)
    def test_only_admin_manages_employees(self, action, admin_emp, manager_emp, staff_emp):
        assert can(admin_emp, action)
        assert not can(manager_emp, action)
        assert not can(staff_emp, action)

    def test_admin_has_every_permission(self, admin_emp):
        """Owner requirement: the Administrator has full access to the ERP."""
        assert all(can(admin_emp, action) for action in PERMISSIONS)

    def test_every_action_allows_admin(self):
        assert all(Role.ADMIN in roles for roles in PERMISSIONS.values())

    @pytest.mark.parametrize("action", ["dashboard.view", "account.self", "stock.issue", "purchase.receive"])
    def test_everyday_actions_allowed_for_all_roles(self, action, admin_emp, manager_emp, staff_emp):
        assert can(admin_emp, action) and can(manager_emp, action) and can(staff_emp, action)

    @pytest.mark.parametrize("action", ["finance.view", "purchase.approve", "report.valuation", "product.create"])
    def test_manager_level_actions_denied_to_staff(self, action, manager_emp, staff_emp):
        assert can(manager_emp, action)
        assert not can(staff_emp, action)

    def test_anonymous_user_denied(self):
        assert not can(AnonymousUser(), "dashboard.view")
        assert not can(None, "dashboard.view")

    def test_inactive_user_denied_even_if_admin(self, make_employee):
        user = make_employee(role=Role.ADMIN, is_active=False)
        assert not can(user, "dashboard.view")

    def test_unknown_action_fails_loudly(self, admin_emp):
        with pytest.raises(ValueError):
            can(admin_emp, "user.delete_everything")

    def test_admin_cannot_deactivate_or_change_role_of_self(self, admin_emp, make_employee):
        other = make_employee()
        assert not can(admin_emp, "user.deactivate", admin_emp)
        assert not can(admin_emp, "user.change_role", admin_emp)
        assert can(admin_emp, "user.deactivate", other)

    def test_staff_can_only_edit_own_draft(self, staff_emp, make_employee):
        own = SimpleNamespace(created_by_id=staff_emp.pk)
        others = SimpleNamespace(created_by_id=staff_emp.pk + 999)
        assert can(staff_emp, "purchase.edit_draft", own)
        assert not can(staff_emp, "purchase.edit_draft", others)

    def test_manager_cannot_approve_own_po_but_admin_can(self, manager_emp, admin_emp):
        """BR-13 / D6: separation of duties for managers; administrators are exempt."""
        assert not can(manager_emp, "purchase.approve", SimpleNamespace(created_by_id=manager_emp.pk))
        assert can(manager_emp, "purchase.approve", SimpleNamespace(created_by_id=admin_emp.pk))
        assert can(admin_emp, "purchase.approve", SimpleNamespace(created_by_id=admin_emp.pk))

    def test_security_log_is_admin_only(self):
        assert PERMISSIONS["audit.view_security"] == ADMIN_ONLY
