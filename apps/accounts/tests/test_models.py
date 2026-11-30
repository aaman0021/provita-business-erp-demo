import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.accounts.models import Role, User


@pytest.mark.django_db
class TestEmployeeModel:
    def test_employee_id_is_trimmed_and_upper_cased(self):
        user = User.objects.create_user(employee_id="  pg-0100 ", password="x" * 12, full_name="A B")
        assert user.employee_id == "PG-0100"

    def test_get_by_natural_key_ignores_case(self, make_employee):
        make_employee(employee_id="PG-0200")
        assert User.objects.get_by_natural_key("pg-0200").employee_id == "PG-0200"

    @pytest.mark.parametrize("bad_id", ["", "AB", "PG 0001", "PG_0001", "-PG01", "A" * 21, "PG#1", "পিজি-১"])
    def test_invalid_employee_ids_rejected(self, bad_id):
        with pytest.raises((ValidationError, ValueError)):
            User.objects.create_user(employee_id=bad_id, password="x" * 12, full_name="X")

    @pytest.mark.parametrize("good_id", ["PG1", "PG-0001", "A" * 20, "2024-HR-01"])
    def test_valid_employee_ids_accepted(self, good_id):
        assert User.objects.create_user(employee_id=good_id, password="x" * 12, full_name="X").pk

    def test_duplicate_employee_id_is_rejected_case_insensitively(self, make_employee):
        make_employee(employee_id="PG-0300")
        with pytest.raises(ValidationError):
            User.objects.create_user(employee_id="pg-0300", password="x" * 12, full_name="X")

    def test_email_unique_case_insensitive_but_blank_allowed_many_times(self, make_employee):
        make_employee(email="a@example.com")
        make_employee(email="")
        make_employee(email="")
        with pytest.raises(ValidationError):
            make_employee(email="A@Example.com")

    def test_email_constraint_enforced_in_database(self, make_employee):
        make_employee(email="dup@example.com")
        other = make_employee()
        with pytest.raises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=other.pk).update(email="DUP@example.com")

    def test_role_check_constraint_in_database(self, make_employee):
        user = make_employee()
        with pytest.raises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=user.pk).update(role="SUPERHERO")

    def test_default_role_is_staff(self):
        user = User.objects.create_user(employee_id="PG-0400", password="x" * 12, full_name="X")
        assert user.role == Role.STAFF
        assert not user.is_staff and not user.is_superuser

    def test_create_superuser_is_administrator(self):
        user = User.objects.create_superuser(employee_id="PG-0500", password="x" * 12)
        assert user.role == Role.ADMIN and user.is_superuser and user.is_staff

    def test_password_is_hashed(self, make_employee):
        user = make_employee(password="Plain-Text-123")
        assert user.password != "Plain-Text-123"
        assert user.check_password("Plain-Text-123")
