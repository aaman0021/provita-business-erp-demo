"""Administrator employee management (FR-USR-01…05, BR-19, SEC-03)."""

import pytest
from django.urls import reverse

from apps.accounts import services
from apps.accounts.models import Department, Role, User
from apps.audit.models import Action, ActivityLog
from apps.core.exceptions import BusinessRuleError

NEW_PASSWORD = "Temp-Pass-2026!"


def create_payload(**overrides):
    data = {
        "employee_id": "PG-0042",
        "full_name": "Rahim Uddin",
        "role": Role.STAFF,
        "department": "Warehouse",
        "designation": "Store Keeper",
        "email": "rahim@example.com",
        "password1": NEW_PASSWORD,
        "password2": NEW_PASSWORD,
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
class TestCreateEmployee:
    @pytest.mark.smoke
    def test_admin_creates_employee_with_role(self, client_for, admin_emp):
        response = client_for(admin_emp).post(reverse("accounts:employee_create"), create_payload())
        assert response.status_code == 302
        user = User.objects.get(employee_id="PG-0042")
        assert user.role == Role.STAFF
        assert not user.must_change_password  # forced change is off by default (owner request)
        assert user.check_password(NEW_PASSWORD)
        log = ActivityLog.objects.get(action=Action.CREATE, entity_id=str(user.pk))
        assert log.actor == admin_emp

    def test_blank_password_gives_default_password(self, client, client_for, admin_emp, settings):
        """Owner request: leaving the password empty uses DEFAULT_EMPLOYEE_PASSWORD (87654321)."""
        settings.DEFAULT_EMPLOYEE_PASSWORD = "87654321"
        client_for(admin_emp).post(reverse("accounts:employee_create"), create_payload(password1="", password2=""))
        user = User.objects.get(employee_id="PG-0042")
        assert user.check_password("87654321")
        assert user.password != "87654321"  # stored as a hash, never as plain text
        client.logout()
        response = client.post(reverse("accounts:login"), {"username": "PG-0042", "password": "87654321"})
        assert response.status_code == 302

    def test_eight_digit_password_is_accepted(self, client_for, admin_emp):
        client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(password1="87654321", password2="87654321")
        )
        assert User.objects.get(employee_id="PG-0042").check_password("87654321")

    def test_only_one_password_box_filled_is_rejected(self, client_for, admin_emp):
        response = client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(password1="87654321", password2="")
        )
        assert response.status_code == 200
        assert not User.objects.filter(employee_id="PG-0042").exists()

    def test_new_employee_must_change_password_when_setting_on(self, client, client_for, admin_emp, settings):
        settings.FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN = True
        client_for(admin_emp).post(reverse("accounts:employee_create"), create_payload())
        client.logout()
        response = client.post(reverse("accounts:login"), {"username": "pg-0042", "password": NEW_PASSWORD})
        assert response.status_code == 302
        assert client.get(reverse("core:dashboard")).url == reverse("accounts:password_change")

    def test_duplicate_employee_id_rejected(self, client_for, admin_emp, make_employee):
        make_employee(employee_id="PG-0042")
        response = client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(employee_id="pg-0042", email="")
        )
        assert response.status_code == 200
        assert "already exists" in response.content.decode()

    def test_mismatched_passwords_rejected(self, client_for, admin_emp):
        response = client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(password2="Something-Else-1")
        )
        assert response.status_code == 200
        assert not User.objects.filter(employee_id="PG-0042").exists()

    def test_password_shorter_than_eight_rejected(self, client_for, admin_emp):
        response = client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(password1="1234567", password2="1234567")
        )
        assert response.status_code == 200
        assert not User.objects.filter(employee_id="PG-0042").exists()

    def test_extra_fields_are_ignored(self, client_for, admin_emp):
        """SEC-03: posting is_superuser / is_staff must not grant them."""
        client_for(admin_emp).post(
            reverse("accounts:employee_create"),
            create_payload(is_superuser="on", is_staff="on", failed_login_count="99"),
        )
        user = User.objects.get(employee_id="PG-0042")
        assert not user.is_superuser and not user.is_staff and user.failed_login_count == 0

    def test_form_suggests_next_employee_id(self, client_for, admin_emp, make_employee, settings):
        settings.EMPLOYEE_ID_PREFIX = "PG-"
        make_employee(employee_id="PG-0009")
        make_employee(employee_id="PG-0011")
        make_employee(employee_id="HR-0500")
        assert services.suggest_next_employee_id() == "PG-0012"
        response = client_for(admin_emp).get(reverse("accounts:employee_create"))
        assert 'value="PG-0012"' in response.content.decode()

    @pytest.mark.parametrize("role_fixture", ["manager_emp", "staff_emp"])
    def test_non_admin_cannot_create_employee(self, request, client_for, role_fixture):
        user = request.getfixturevalue(role_fixture)
        response = client_for(user).post(reverse("accounts:employee_create"), create_payload())
        assert response.status_code == 403
        assert not User.objects.filter(employee_id="PG-0042").exists()

    def test_xss_in_name_is_escaped(self, client_for, admin_emp):
        client_for(admin_emp).post(
            reverse("accounts:employee_create"), create_payload(full_name="<script>alert(1)</script>")
        )
        html = client_for(admin_emp).get(reverse("accounts:employee_list")).content.decode()
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


@pytest.mark.django_db
class TestUpdateEmployee:
    def test_admin_changes_role_and_it_is_logged(self, client_for, admin_emp, staff_emp):
        response = client_for(admin_emp).post(
            reverse("accounts:employee_update", args=[staff_emp.pk]),
            {"full_name": staff_emp.full_name, "role": Role.MANAGER, "department": "", "designation": "", "email": ""},
        )
        assert response.status_code == 302
        staff_emp.refresh_from_db()
        assert staff_emp.role == Role.MANAGER
        log = ActivityLog.objects.get(action=Action.ROLE_CHANGE, entity_id=str(staff_emp.pk))
        assert log.changes == {"role": [Role.STAFF, Role.MANAGER]}

    def test_role_change_applies_on_next_request(self, client, client_for, admin_emp, staff_emp):
        """EC-06: promoting staff to admin gives access immediately."""
        services.update_employee(actor=admin_emp, user=staff_emp, data={"role": Role.ADMIN})
        client.force_login(User.objects.get(pk=staff_emp.pk))
        assert client.get(reverse("accounts:employee_list")).status_code == 200

    def test_employee_id_cannot_be_changed(self, client_for, admin_emp, staff_emp):
        original = staff_emp.employee_id
        client_for(admin_emp).post(
            reverse("accounts:employee_update", args=[staff_emp.pk]),
            {"employee_id": "HACK-001", "full_name": "New Name", "role": Role.STAFF, "email": ""},
        )
        staff_emp.refresh_from_db()
        assert staff_emp.employee_id == original
        assert staff_emp.full_name == "New Name"

    def test_admin_cannot_change_own_role(self, admin_emp, make_employee):
        make_employee(role=Role.ADMIN)  # another admin exists, so only the self-rule applies
        with pytest.raises(BusinessRuleError, match="own role"):
            services.update_employee(actor=admin_emp, user=admin_emp, data={"role": Role.STAFF})

    def test_own_role_field_is_disabled_in_form(self, client_for, admin_emp):
        response = client_for(admin_emp).post(
            reverse("accounts:employee_update", args=[admin_emp.pk]),
            {"full_name": "Alice A.", "role": Role.STAFF, "email": ""},
        )
        assert response.status_code == 302
        admin_emp.refresh_from_db()
        assert admin_emp.role == Role.ADMIN and admin_emp.full_name == "Alice A."

    def test_last_active_admin_cannot_be_demoted(self, make_employee):
        """BR-19 (defence in depth): if the acting admin was deactivated by another request a moment
        ago, the target is now the last active admin and must not be demoted."""
        acting = make_employee(role=Role.ADMIN)
        target = make_employee(role=Role.ADMIN)
        User.objects.filter(pk=acting.pk).update(is_active=False)  # `acting` in memory is still active
        with pytest.raises(BusinessRuleError, match="last active Administrator"):
            services.update_employee(actor=acting, user=target, data={"role": Role.STAFF})

    def test_admin_can_demote_another_admin_when_others_remain(self, admin_emp, make_employee):
        other_admin = make_employee(role=Role.ADMIN)
        services.update_employee(actor=admin_emp, user=other_admin, data={"role": Role.MANAGER})
        other_admin.refresh_from_db()
        assert other_admin.role == Role.MANAGER

    def test_duplicate_email_rejected_on_update(self, client_for, admin_emp, make_employee):
        make_employee(email="taken@example.com")
        target = make_employee()
        response = client_for(admin_emp).post(
            reverse("accounts:employee_update", args=[target.pk]),
            {"full_name": target.full_name, "role": Role.STAFF, "email": "TAKEN@example.com"},
        )
        assert response.status_code == 200
        assert "already uses this email" in response.content.decode()


@pytest.mark.django_db
class TestActivation:
    def test_admin_deactivates_and_reactivates(self, client_for, admin_emp, staff_emp):
        client = client_for(admin_emp)
        url = reverse("accounts:employee_set_active", args=[staff_emp.pk])
        client.post(url, {"active": "0"})
        staff_emp.refresh_from_db()
        assert not staff_emp.is_active
        client.post(url, {"active": "1"})
        staff_emp.refresh_from_db()
        assert staff_emp.is_active
        actions = set(ActivityLog.objects.filter(entity_id=str(staff_emp.pk)).values_list("action", flat=True))
        assert {Action.DEACTIVATE, Action.REACTIVATE} <= actions

    def test_status_change_requires_post(self, client_for, admin_emp, staff_emp):
        response = client_for(admin_emp).get(reverse("accounts:employee_set_active", args=[staff_emp.pk]))
        assert response.status_code == 405

    def test_admin_cannot_deactivate_self(self, client_for, admin_emp, make_employee):
        make_employee(role=Role.ADMIN)
        client_for(admin_emp).post(reverse("accounts:employee_set_active", args=[admin_emp.pk]), {"active": "0"})
        admin_emp.refresh_from_db()
        assert admin_emp.is_active

    def test_last_active_admin_cannot_be_deactivated(self, make_employee):
        """BR-19: same race as above, for deactivation."""
        acting = make_employee(role=Role.ADMIN)
        target = make_employee(role=Role.ADMIN)
        User.objects.filter(pk=acting.pk).update(is_active=False)
        with pytest.raises(BusinessRuleError, match="last active Administrator"):
            services.set_employee_active(actor=acting, user=target, active=False)

    def test_admin_can_deactivate_another_admin_when_others_remain(self, admin_emp, make_employee):
        other_admin = make_employee(role=Role.ADMIN)
        services.set_employee_active(actor=admin_emp, user=other_admin, active=False)
        other_admin.refresh_from_db()
        assert not other_admin.is_active

    def test_reactivation_clears_lockout(self, admin_emp, make_employee):
        from django.utils import timezone

        user = make_employee(is_active=False, failed_login_count=3, locked_until=timezone.now())
        services.set_employee_active(actor=admin_emp, user=user, active=True)
        user.refresh_from_db()
        assert user.is_active and user.failed_login_count == 0 and user.locked_until is None


@pytest.mark.django_db
class TestPasswordReset:
    def test_reset_sets_temporary_password_and_unlocks(self, client_for, admin_emp, staff_emp):
        from django.utils import timezone

        User.objects.filter(pk=staff_emp.pk).update(locked_until=timezone.now() + timezone.timedelta(minutes=10))
        response = client_for(admin_emp).post(
            reverse("accounts:employee_reset_password", args=[staff_emp.pk]),
            {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        assert response.status_code == 302
        staff_emp.refresh_from_db()
        assert staff_emp.check_password(NEW_PASSWORD)
        assert staff_emp.locked_until is None

    def test_reset_with_blank_boxes_uses_default_password(self, client_for, admin_emp, staff_emp, settings):
        settings.DEFAULT_EMPLOYEE_PASSWORD = "87654321"
        client_for(admin_emp).post(
            reverse("accounts:employee_reset_password", args=[staff_emp.pk]),
            {"new_password1": "", "new_password2": ""},
        )
        staff_emp.refresh_from_db()
        assert staff_emp.check_password("87654321")

    def test_reset_log_contains_no_password(self, admin_emp, staff_emp):
        """SEC-15."""
        services.reset_employee_password(actor=admin_emp, user=staff_emp, new_password=NEW_PASSWORD)
        log = ActivityLog.objects.get(action=Action.PASSWORD_RESET)
        assert NEW_PASSWORD not in str(log.changes)
        assert "password" not in log.changes


@pytest.mark.django_db
class TestEmployeeList:
    def test_search_and_filters(self, client_for, admin_emp, make_employee):
        # The department now lives on the HR record; searching accounts still finds it by department name.
        karim = make_employee(employee_id="WH-0001", full_name="Karim Uddin")
        karim.employee_record.department = Department.objects.create(code="WH", name="Warehouse")
        karim.employee_record.save()
        make_employee(employee_id="AC-0001", full_name="Nadia Accounts", role=Role.MANAGER, is_active=False)
        client = client_for(admin_emp)
        html = client.get(reverse("accounts:employee_list"), {"q": "warehouse"}).content.decode()
        assert "WH-0001" in html and "AC-0001" not in html
        html = client.get(reverse("accounts:employee_list"), {"role": Role.MANAGER}).content.decode()
        assert "AC-0001" in html and "WH-0001" not in html
        html = client.get(reverse("accounts:employee_list"), {"status": "inactive"}).content.decode()
        assert "AC-0001" in html and "WH-0001" not in html

    @pytest.mark.parametrize("query", ["%", "_", "'", "\\", "' OR 1=1 --"])
    def test_special_characters_in_search_do_not_error(self, client_for, admin_emp, query):
        """EC-12 / SEC-10."""
        assert client_for(admin_emp).get(reverse("accounts:employee_list"), {"q": query}).status_code == 200

    @pytest.mark.parametrize("page", ["999", "abc", "-1"])
    def test_bad_page_numbers_are_handled(self, client_for, admin_emp, page):
        assert client_for(admin_emp).get(reverse("accounts:employee_list"), {"page": page}).status_code == 200
