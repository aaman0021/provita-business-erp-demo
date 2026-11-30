"""The Phase 2 data migration (accounts 0002 → 0004) on a real database, forward and backward.

Forward: free-text department/designation on login accounts become Department/Designation records, every
account gets an Employee record with the same Employee ID, and the text columns are dropped.
Backward: the text comes back and the records are removed, so the change can be rolled back safely.
"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("accounts", "0002_hr_records")]
AFTER = [("accounts", "0004_drop_user_text_department")]


def _migrate(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(target)
    return executor.loader.project_state(target).apps


@pytest.mark.django_db(transaction=True)
def test_hr_data_migration_forward_and_backward():
    try:
        old = _migrate(BEFORE)
        User = old.get_model("accounts", "User")
        for employee_id, department, designation in [
            ("MIG-0001", "Warehouse", "Store Keeper"),
            ("MIG-0002", " warehouse ", "Store keeper"),  # same names, different spelling
            ("MIG-0003", "", ""),
        ]:
            User.objects.create(
                employee_id=employee_id,
                full_name=f"Person {employee_id}",
                email=f"{employee_id.lower()}@example.com",
                department=department,
                designation=designation,
                password="!",
            )

        new = _migrate(AFTER)
        User, Employee = new.get_model("accounts", "User"), new.get_model("accounts", "Employee")
        Department, Designation = new.get_model("accounts", "Department"), new.get_model("accounts", "Designation")
        assert list(Department.objects.values_list("name", flat=True)) == ["Warehouse"]
        assert list(Designation.objects.values_list("title", flat=True)) == ["Store Keeper"]
        assert Employee.objects.count() == User.objects.count() == 3
        for user in User.objects.select_related("employee_record"):
            record = user.employee_record
            assert record.employee_id == user.employee_id
            assert (record.full_name, record.email) == (user.full_name, user.email)
            assert record.status == "ACTIVE"
        third = Employee.objects.get(employee_id="MIG-0003")
        assert third.department_id is None and third.designation_id is None

        old = _migrate(BEFORE)
        User = old.get_model("accounts", "User")
        restored = {u.employee_id: (u.department, u.designation) for u in User.objects.all()}
        assert restored["MIG-0001"] == ("Warehouse", "Store Keeper")
        assert restored["MIG-0003"] == ("", "")
        assert old.get_model("accounts", "Employee").objects.count() == 0
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
