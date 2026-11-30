"""The activity log is append-only (FR-AUD-03, SEC-14) and never stores secrets (SEC-15)."""

import pytest

from apps.audit.models import Action, ActivityLog, ImmutableRecordError
from apps.audit.services import diff, log_activity


@pytest.mark.django_db
class TestActivityLog:
    def test_log_records_actor_entity_and_ip(self, rf, admin_emp, staff_emp):
        request = rf.get("/", REMOTE_ADDR="10.1.2.3")
        entry = log_activity(actor=admin_emp, action=Action.UPDATE, entity=staff_emp, request=request)
        assert entry.actor == admin_emp
        assert entry.actor_employee_id == admin_emp.employee_id
        assert entry.entity_type == "User" and entry.entity_id == str(staff_emp.pk)
        assert entry.ip_address == "10.1.2.3"

    def test_entry_cannot_be_updated(self, admin_emp):
        entry = log_activity(actor=admin_emp, action=Action.LOGIN)
        entry.action = Action.LOGOUT
        with pytest.raises(ImmutableRecordError):
            entry.save()

    def test_entry_cannot_be_deleted(self, admin_emp):
        entry = log_activity(actor=admin_emp, action=Action.LOGIN)
        with pytest.raises(ImmutableRecordError):
            entry.delete()

    def test_bulk_update_and_delete_blocked(self, admin_emp):
        log_activity(actor=admin_emp, action=Action.LOGIN)
        with pytest.raises(ImmutableRecordError):
            ActivityLog.objects.all().update(action=Action.LOGOUT)
        with pytest.raises(ImmutableRecordError):
            ActivityLog.objects.all().delete()

    def test_sensitive_fields_are_dropped(self, admin_emp):
        entry = log_activity(
            actor=admin_emp,
            action=Action.UPDATE,
            changes={"password": ["a", "b"], "token": ["x", "y"], "full_name": ["Old", "New"]},
        )
        assert entry.changes == {"full_name": ["Old", "New"]}

    def test_anonymous_actor_keeps_typed_employee_id(self):
        entry = log_activity(action=Action.LOGIN_FAILED, actor_employee_id="GHOST-1")
        assert entry.actor is None and entry.actor_employee_id == "GHOST-1"


def test_diff_returns_only_changed_fields():
    assert diff({"a": "1", "b": "2"}, {"a": "1", "b": "3"}) == {"b": ["2", "3"]}
    assert diff({"password": "x"}, {"password": "y"}) == {}
