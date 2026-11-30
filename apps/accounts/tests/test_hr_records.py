"""Phase 2 — HR records: employees, departments, designations, and their link to login accounts.

Business rules tested here (docs/04-business-workflows-and-rules.md):
BR-23 leavers lose access · BR-24 departments/designations in use cannot be deactivated ·
login ⇔ HR record consistency · no loops in the organisation chart · requisition privacy for requesters.
"""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.accounts import services
from apps.accounts.models import Department, Employee, EmploymentStatus, Role, User
from apps.audit.models import Action, ActivityLog
from apps.core.exceptions import BusinessRuleError


@pytest.fixture
def hr_emp(make_employee):
    return make_employee(role=Role.HR_OFFICER, full_name="Hasan HR")


@pytest.fixture
def general_emp(make_employee):
    return make_employee(role=Role.EMPLOYEE, full_name="Gita General")


@pytest.fixture
def dept(db):
    return Department.objects.create(code="WH", name="Warehouse")


def _record(actor, employee_id, status=None, **data):
    """Create an HR record. New records always start Active; another status is set through the
    (logged) status change, exactly as an HR Officer would do it."""
    record = services.create_employee_record(
        actor=actor, data={"employee_id": employee_id, "full_name": f"Person {employee_id}", **data}
    )
    if status and status != EmploymentStatus.ACTIVE:
        record = services.change_employment_status(actor=actor, record=record, status=status)
    return record


# --- Login account ⇔ HR record -----------------------------------------------------------


@pytest.mark.django_db
class TestAccountsBelongToRecords:
    def test_every_login_has_a_record_with_the_same_employee_id(self, admin_emp, staff_emp, hr_emp):
        for user in User.objects.all():
            assert user.employee_record is not None
            assert user.employee_record.employee_id == user.employee_id
            assert user.employee_record.full_name == user.full_name

    def test_new_records_always_start_active(self, hr_emp):
        record = services.create_employee_record(
            actor=hr_emp, data={"employee_id": "PG-0099", "full_name": "New", "status": EmploymentStatus.RESIGNED}
        )
        assert record.status == EmploymentStatus.ACTIVE

    def test_hr_record_can_exist_without_a_login(self, hr_emp):
        record = _record(hr_emp, "PG-0100", status=EmploymentStatus.ACTIVE)
        assert record.account is None
        assert not User.objects.filter(employee_id="PG-0100").exists()

    def test_account_for_existing_record_links_it_and_takes_the_hr_name(self, admin_emp, hr_emp):
        record = _record(hr_emp, "PG-0101", email="driver@example.com")
        user = services.create_employee(
            actor=admin_emp, password="87654321", employee_id="pg-0101", full_name="Typed Differently", role=Role.STAFF
        )
        assert user.employee_record == record
        assert user.full_name == record.full_name and user.email == "driver@example.com"
        assert Employee.objects.filter(employee_id="PG-0101").count() == 1

    def test_second_account_for_the_same_record_is_refused(self, admin_emp):
        services.create_employee(
            actor=admin_emp, password="87654321", employee_id="PG-0102", full_name="A", role=Role.STAFF
        )
        with pytest.raises(BusinessRuleError, match="already has a login"):
            services.create_employee(
                actor=admin_emp, password="87654321", employee_id="PG-0102", full_name="B", role=Role.STAFF
            )

    def test_no_account_for_someone_who_has_left(self, admin_emp, hr_emp):
        _record(hr_emp, "PG-0103", status=EmploymentStatus.RESIGNED)
        with pytest.raises(BusinessRuleError, match="resigned"):
            services.create_employee(
                actor=admin_emp, password="87654321", employee_id="PG-0103", full_name="X", role=Role.STAFF
            )
        assert not User.objects.filter(employee_id="PG-0103").exists()

    def test_editing_the_record_updates_the_login_name_and_email(self, hr_emp, staff_emp):
        services.update_employee_record(
            actor=hr_emp,
            record=staff_emp.employee_record,
            data={"full_name": "Renamed Person", "email": "New@Example.com"},
        )
        staff_emp.refresh_from_db()
        assert staff_emp.full_name == "Renamed Person" and staff_emp.email == "new@example.com"

    def test_editing_the_account_updates_the_record(self, admin_emp, staff_emp):
        services.update_employee(actor=admin_emp, user=staff_emp, data={"full_name": "Changed On Account"})
        staff_emp.employee_record.refresh_from_db()
        assert staff_emp.employee_record.full_name == "Changed On Account"

    def test_email_is_unique_across_records_including_people_without_login(self, admin_emp, hr_emp, staff_emp):
        _record(hr_emp, "PG-0104", email="shared@example.com")
        with pytest.raises(BusinessRuleError, match="email"):
            services.update_employee(actor=admin_emp, user=staff_emp, data={"email": "SHARED@example.com"})

    def test_next_employee_id_counts_people_without_login(self, hr_emp, settings):
        settings.EMPLOYEE_ID_PREFIX = "PG-"
        _record(hr_emp, "PG-0450")
        assert services.suggest_next_employee_id() == "PG-0451"


# --- Employment status: leavers lose access (BR-23) -----------------------------------------


@pytest.mark.django_db
class TestEmploymentStatus:
    @pytest.mark.parametrize("status", [EmploymentStatus.RESIGNED, EmploymentStatus.TERMINATED])
    def test_leaver_account_is_deactivated_in_the_same_step(self, hr_emp, staff_emp, status):
        services.change_employment_status(actor=hr_emp, record=staff_emp.employee_record, status=status)
        staff_emp.refresh_from_db()
        assert not staff_emp.is_active
        assert ActivityLog.objects.filter(action=Action.DEACTIVATE, entity_id=str(staff_emp.pk)).exists()

    def test_on_leave_keeps_the_login(self, hr_emp, staff_emp):
        services.change_employment_status(
            actor=hr_emp, record=staff_emp.employee_record, status=EmploymentStatus.ON_LEAVE
        )
        staff_emp.refresh_from_db()
        assert staff_emp.is_active

    def test_leaver_account_cannot_be_reactivated(self, admin_emp, hr_emp, staff_emp):
        services.change_employment_status(
            actor=hr_emp, record=staff_emp.employee_record, status=EmploymentStatus.RESIGNED
        )
        with pytest.raises(BusinessRuleError, match="resigned"):
            services.set_employee_active(actor=admin_emp, user=staff_emp, active=True)

    def test_leaver_cannot_log_in(self, client, hr_emp, staff_emp):
        services.change_employment_status(
            actor=hr_emp, record=staff_emp.employee_record, status=EmploymentStatus.TERMINATED
        )
        response = client.post(
            reverse("accounts:login"), {"username": staff_emp.employee_id, "password": "Test-pass-123"}
        )
        assert response.status_code == 200 and "_auth_user_id" not in client.session

    def test_last_active_admin_cannot_be_marked_as_left(self, hr_emp, admin_emp):
        with pytest.raises(BusinessRuleError, match="last active Administrator"):
            services.change_employment_status(
                actor=hr_emp, record=admin_emp.employee_record, status=EmploymentStatus.RESIGNED
            )
        admin_emp.refresh_from_db()
        assert admin_emp.is_active

    def test_nobody_marks_themselves_as_left(self, hr_emp):
        with pytest.raises(BusinessRuleError, match="yourself"):
            services.change_employment_status(
                actor=hr_emp, record=hr_emp.employee_record, status=EmploymentStatus.RESIGNED
            )

    def test_status_change_is_logged(self, hr_emp, staff_emp):
        services.change_employment_status(
            actor=hr_emp, record=staff_emp.employee_record, status=EmploymentStatus.ON_LEAVE
        )
        log = ActivityLog.objects.get(entity_type="Employee", action=Action.UPDATE)
        assert log.changes == {"status": ["ACTIVE", "ON_LEAVE"]}

    def test_directory_lists_only_working_people(self, client_for, staff_emp, hr_emp):
        _record(hr_emp, "PG-0200", full_name="On Leave Person", status=EmploymentStatus.ON_LEAVE)
        _record(hr_emp, "PG-0201", full_name="Gone Person", status=EmploymentStatus.RESIGNED)
        html = client_for(staff_emp).get(reverse("accounts:directory")).content.decode()
        assert "On Leave Person" in html and "Gone Person" not in html


# --- Departments, designations, organisation chart (BR-24) -----------------------------------


@pytest.mark.django_db
class TestOrganisation:
    def test_department_cannot_be_placed_under_its_own_child(self, hr_emp):
        parent = services.create_department(actor=hr_emp, data={"code": "ops", "name": "Operations"})
        child = services.create_department(actor=hr_emp, data={"code": "WH2", "name": "Store", "parent": parent})
        assert parent.code == "OPS"
        with pytest.raises(ValidationError):
            services.update_department(actor=hr_emp, department=parent, data={"parent": child})

    def test_department_with_working_employees_cannot_be_deactivated(self, hr_emp, dept):
        _record(hr_emp, "PG-0300", department=dept)
        with pytest.raises(BusinessRuleError, match="working employee"):
            services.set_department_active(actor=hr_emp, department=dept, active=False)

    def test_department_of_leavers_only_can_be_deactivated(self, hr_emp, dept):
        _record(hr_emp, "PG-0301", department=dept, status=EmploymentStatus.RESIGNED)
        services.set_department_active(actor=hr_emp, department=dept, active=False)
        dept.refresh_from_db()
        assert not dept.is_active

    def test_department_with_active_sub_department_cannot_be_deactivated(self, hr_emp, dept):
        services.create_department(actor=hr_emp, data={"code": "WH-A", "name": "Store A", "parent": dept})
        with pytest.raises(BusinessRuleError, match="sub-department"):
            services.set_department_active(actor=hr_emp, department=dept, active=False)

    def test_inactive_department_is_not_assignable(self, hr_emp, dept):
        services.set_department_active(actor=hr_emp, department=dept, active=False)
        # `dept` is now a stale object that still says is_active=True; the service must not trust it.
        with pytest.raises(BusinessRuleError, match="inactive"):
            _record(hr_emp, "PG-0302", department=dept)

    def test_designation_in_use_cannot_be_deactivated(self, hr_emp):
        title = services.create_designation(actor=hr_emp, data={"title": "Driver"})
        _record(hr_emp, "PG-0303", designation=title)
        with pytest.raises(BusinessRuleError, match="still hold"):
            services.set_designation_active(actor=hr_emp, designation=title, active=False)

    def test_names_are_unique_ignoring_case(self, hr_emp, dept):
        with pytest.raises(ValidationError):
            services.create_department(actor=hr_emp, data={"code": "WH9", "name": "WAREHOUSE"})
        services.create_designation(actor=hr_emp, data={"title": "Driver"})
        with pytest.raises(ValidationError):
            services.create_designation(actor=hr_emp, data={"title": "driver"})

    def test_reporting_line_cannot_loop(self, hr_emp):
        boss = _record(hr_emp, "PG-0310")
        worker = _record(hr_emp, "PG-0311", reports_to=boss)
        with pytest.raises(ValidationError):
            services.update_employee_record(actor=hr_emp, record=boss, data={"reports_to": worker})

    def test_leaver_cannot_be_a_line_manager(self, hr_emp):
        gone = _record(hr_emp, "PG-0312", status=EmploymentStatus.RESIGNED)
        with pytest.raises(BusinessRuleError, match="left"):
            _record(hr_emp, "PG-0313", reports_to=gone)


# --- Who may do what (service layer, not just the screens) ------------------------------------


@pytest.mark.django_db
class TestHrPermissions:
    def test_hr_officer_cannot_create_login_accounts(self, hr_emp):
        with pytest.raises(PermissionDenied):
            services.create_employee(actor=hr_emp, password="87654321", employee_id="PG-0400", full_name="X")

    @pytest.mark.parametrize("fixture", ["manager_emp", "staff_emp", "general_emp"])
    def test_other_roles_cannot_change_hr_records(self, request, fixture, dept):
        user = request.getfixturevalue(fixture)
        with pytest.raises(PermissionDenied):
            _record(user, "PG-0401")
        with pytest.raises(PermissionDenied):
            services.set_department_active(actor=user, department=dept, active=False)
        with pytest.raises(PermissionDenied):
            services.change_employment_status(actor=user, record=user.employee_record, status=EmploymentStatus.RESIGNED)

    def test_permissions_page_shows_every_role_and_the_matrix(self, client_for, admin_emp):
        html = client_for(admin_emp).get(reverse("accounts:permission_list")).content.decode()
        for label in Role.labels:
            assert label in html
        assert "employee.manage" in html and "purchase.approve" in html

    def test_roles_page_lists_the_people_in_each_role(self, client_for, admin_emp, hr_emp):
        html = client_for(admin_emp).get(reverse("accounts:role_list")).content.decode()
        for label in Role.labels:
            assert label in html
        assert admin_emp.full_name in html and hr_emp.full_name in html

    def test_create_login_prefills_from_the_hr_record(self, client_for, admin_emp, hr_emp):
        record = _record(hr_emp, "PG-0402", full_name="Prefilled Person")
        html = client_for(admin_emp).get(reverse("accounts:employee_create"), {"employee": record.pk}).content.decode()
        assert 'value="PG-0402"' in html and 'value="Prefilled Person"' in html


# --- Store requisitions for requesters outside the store ---------------------------------------


@pytest.mark.django_db
class TestRequisitionPrivacy:
    @pytest.fixture
    def requisitions(self, general_emp, staff_emp, make_product):
        from apps.requisitions import services as sr

        product = make_product()
        own = sr.create_requisition(
            actor=general_emp, department="Production", purpose="Own", lines=[{"product": product, "quantity": 1}]
        )
        other = sr.create_requisition(
            actor=staff_emp, department="Warehouse", purpose="Other", lines=[{"product": product, "quantity": 1}]
        )
        return own, other

    def test_general_employee_lists_only_their_own(self, client_for, general_emp, requisitions):
        own, other = requisitions
        html = client_for(general_emp).get(reverse("requisitions:sr_list")).content.decode()
        assert own.sr_number in html and other.sr_number not in html

    def test_general_employee_cannot_open_someone_elses(self, client_for, general_emp, requisitions):
        own, other = requisitions
        client = client_for(general_emp)
        assert client.get(reverse("requisitions:sr_detail", args=[own.pk])).status_code == 200
        assert client.get(reverse("requisitions:sr_detail", args=[other.pk])).status_code == 403

    def test_general_employee_can_submit_their_own(self, general_emp, requisitions):
        from apps.requisitions import services as sr
        from apps.requisitions.models import SRStatus

        own, _ = requisitions
        sr.submit_requisition(actor=general_emp, sr=own)
        own.refresh_from_db()
        assert own.status == SRStatus.SUBMITTED

    def test_store_staff_still_see_everyone(self, client_for, staff_emp, requisitions):
        own, other = requisitions
        html = client_for(staff_emp).get(reverse("requisitions:sr_list")).content.decode()
        assert own.sr_number in html and other.sr_number in html

    def test_requisition_form_suggests_the_requesters_department(self, client_for, general_emp, dept):
        general_emp.employee_record.department = dept
        general_emp.employee_record.save()
        html = client_for(general_emp).get(reverse("requisitions:sr_create")).content.decode()
        assert 'value="Warehouse"' in html
