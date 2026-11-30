"""Login by Employee ID, lockout, forced password change, logout (FR-AUTH-01…06)."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.forms import GENERIC_LOGIN_ERROR
from apps.accounts.models import User
from apps.audit.models import Action, ActivityLog
from conftest import TEST_PASSWORD

LOGIN_URL = reverse("accounts:login")
DASHBOARD_URL = reverse("core:dashboard")


def post_login(client, employee_id, password=TEST_PASSWORD, **extra):
    return client.post(LOGIN_URL, {"username": employee_id, "password": password, **extra})


@pytest.mark.django_db
class TestLogin:
    @pytest.mark.smoke
    def test_login_with_employee_id_redirects_to_dashboard(self, client, make_employee):
        make_employee(employee_id="PG-0007")
        response = post_login(client, "PG-0007")
        assert response.status_code == 302
        assert response.url == DASHBOARD_URL

    def test_employee_id_is_case_insensitive(self, client, make_employee):
        make_employee(employee_id="PG-0008")
        assert post_login(client, "  pg-0008 ").status_code == 302

    def test_wrong_password_shows_generic_error(self, client, staff_emp):
        response = post_login(client, staff_emp.employee_id, "wrong-password")
        assert response.status_code == 200
        assert GENERIC_LOGIN_ERROR in response.content.decode()

    def test_unknown_employee_id_shows_same_generic_error(self, client):
        """SEC-06: the message must not reveal whether the Employee ID exists."""
        response = post_login(client, "NOPE-9999", "whatever-123")
        assert GENERIC_LOGIN_ERROR in response.content.decode()
        log = ActivityLog.objects.get(action=Action.LOGIN_FAILED)
        assert log.actor is None and log.actor_employee_id == "NOPE-9999"

    def test_inactive_employee_cannot_log_in(self, client, make_employee):
        user = make_employee(is_active=False)
        response = post_login(client, user.employee_id)
        assert response.status_code == 200
        assert GENERIC_LOGIN_ERROR in response.content.decode()

    def test_successful_login_and_logout_are_logged(self, client, staff_emp):
        post_login(client, staff_emp.employee_id)
        client.post(reverse("accounts:logout"))
        actions = list(ActivityLog.objects.filter(actor=staff_emp).values_list("action", flat=True))
        assert Action.LOGIN in actions and Action.LOGOUT in actions

    def test_logout_requires_post(self, client_for, staff_emp):
        client = client_for(staff_emp)
        assert client.get(reverse("accounts:logout")).status_code == 405
        assert client.get(DASHBOARD_URL).status_code == 200  # still logged in

    def test_external_next_url_is_ignored(self, client, staff_emp):
        """EC-27 / SEC-11: no open redirect."""
        response = post_login(client, staff_emp.employee_id, next="https://evil.example/phish")
        assert response.status_code == 302
        assert response.url == DASHBOARD_URL

    def test_internal_next_url_is_followed(self, client, admin_emp):
        target = reverse("accounts:employee_list")
        response = post_login(client, admin_emp.employee_id, next=target)
        assert response.url == target

    def test_already_logged_in_user_is_redirected_from_login_page(self, client_for, staff_emp):
        assert client_for(staff_emp).get(LOGIN_URL).status_code == 302

    def test_login_page_requires_csrf_token(self, staff_emp):
        from django.test import Client

        strict = Client(enforce_csrf_checks=True)
        response = strict.post(LOGIN_URL, {"username": staff_emp.employee_id, "password": TEST_PASSWORD})
        assert response.status_code == 403


@pytest.mark.django_db
class TestLockout:
    def test_account_locks_after_five_failures(self, client, staff_emp):
        for _ in range(5):
            post_login(client, staff_emp.employee_id, "wrong-password")
        staff_emp.refresh_from_db()
        assert staff_emp.is_locked()
        assert ActivityLog.objects.filter(action=Action.ACCOUNT_LOCKED, entity_id=str(staff_emp.pk)).exists()

    def test_four_failures_do_not_lock(self, client, staff_emp):
        for _ in range(4):
            post_login(client, staff_emp.employee_id, "wrong-password")
        staff_emp.refresh_from_db()
        assert not staff_emp.is_locked()
        assert staff_emp.failed_login_count == 4

    def test_locked_account_rejects_correct_password(self, client, staff_emp):
        """EC-25: same generic message while locked."""
        for _ in range(5):
            post_login(client, staff_emp.employee_id, "wrong-password")
        response = post_login(client, staff_emp.employee_id, TEST_PASSWORD)
        assert response.status_code == 200
        assert GENERIC_LOGIN_ERROR in response.content.decode()

    def test_lock_expires_after_lockout_period(self, client, staff_emp):
        User.objects.filter(pk=staff_emp.pk).update(
            locked_until=timezone.now() - timedelta(seconds=1), failed_login_count=0
        )
        assert post_login(client, staff_emp.employee_id).status_code == 302
        staff_emp.refresh_from_db()
        assert staff_emp.locked_until is None

    def test_successful_login_resets_failure_counter(self, client, staff_emp):
        for _ in range(3):
            post_login(client, staff_emp.employee_id, "wrong-password")
        post_login(client, staff_emp.employee_id)
        staff_emp.refresh_from_db()
        assert staff_emp.failed_login_count == 0


@pytest.mark.django_db
class TestForcedPasswordChange:
    def test_temporary_password_forces_change_before_anything_else(self, client_for, make_employee):
        user = make_employee(must_change_password=True)
        client = client_for(user)
        response = client.get(DASHBOARD_URL)
        assert response.status_code == 302
        assert response.url == reverse("accounts:password_change")

    def test_changing_password_clears_the_flag(self, client_for, make_employee):
        user = make_employee(must_change_password=True)
        client = client_for(user)
        response = client.post(
            reverse("accounts:password_change"),
            {"old_password": TEST_PASSWORD, "new_password1": "Brand-New-Pass-42", "new_password2": "Brand-New-Pass-42"},
        )
        assert response.status_code == 302
        user.refresh_from_db()
        assert not user.must_change_password
        assert user.check_password("Brand-New-Pass-42")
        assert client.get(DASHBOARD_URL).status_code == 200  # session still valid
        assert ActivityLog.objects.filter(action=Action.PASSWORD_CHANGE, actor=user).exists()

    @pytest.mark.parametrize("weak", ["short1!", "1234567", "abc"])
    def test_weak_new_passwords_rejected(self, client_for, staff_emp, weak):
        client = client_for(staff_emp)
        response = client.post(
            reverse("accounts:password_change"),
            {"old_password": TEST_PASSWORD, "new_password1": weak, "new_password2": weak},
        )
        assert response.status_code == 200
        staff_emp.refresh_from_db()
        assert staff_emp.check_password(TEST_PASSWORD)


@pytest.mark.django_db
class TestSessions:
    def test_deactivated_employee_is_logged_out_on_next_request(self, client_for, staff_emp):
        """EC-05."""
        client = client_for(staff_emp)
        User.objects.filter(pk=staff_emp.pk).update(is_active=False)
        response = client.get(DASHBOARD_URL)
        assert response.status_code == 302
        assert response.url.startswith(LOGIN_URL)

    def test_session_cookie_settings(self, settings):
        assert settings.SESSION_COOKIE_AGE == 30 * 60
        assert settings.SESSION_SAVE_EVERY_REQUEST is True
        assert settings.SESSION_COOKIE_HTTPONLY is True
