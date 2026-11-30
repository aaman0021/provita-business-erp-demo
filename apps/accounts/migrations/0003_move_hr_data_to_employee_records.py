"""Data migration (Enterprise Upgrade Phase 2, decision D14).

Forward: every distinct free-text department / designation on a login account becomes a Department /
Designation record, every login account gets an Employee (HR) record with the same Employee ID, and the
two are linked. Nothing is deleted here; the old text columns are removed in the next migration.

Backward: copies the names back into the text columns and removes the records created here, so the
schema change can be rolled back without losing data.
"""

import re

from django.db import migrations


def _department_code(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:16] or "DEPT"
    code, n = base, 2
    while code in taken:
        code = f"{base[:16]}-{n}"
        n += 1
    taken.add(code)
    return code


def forward(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    Department = apps.get_model("accounts", "Department")
    Designation = apps.get_model("accounts", "Designation")
    Employee = apps.get_model("accounts", "Employee")

    departments: dict[str, object] = {}
    designations: dict[str, object] = {}
    taken_codes = set(Department.objects.values_list("code", flat=True))

    for user in User.objects.order_by("pk"):
        dept_name = (user.department or "").strip()
        title = (user.designation or "").strip()
        department = None
        if dept_name:
            key = dept_name.lower()
            if key not in departments:
                departments[key] = Department.objects.create(code=_department_code(dept_name, taken_codes), name=dept_name)
            department = departments[key]
        designation = None
        if title:
            key = title.lower()
            if key not in designations:
                designations[key] = Designation.objects.create(title=title)
            designation = designations[key]

        employee = Employee.objects.create(
            employee_id=user.employee_id,
            full_name=user.full_name,
            email=user.email,
            department=department,
            designation=designation,
            joining_date=user.date_joined.date() if user.date_joined else None,
            status="ACTIVE",  # a deactivated login does not mean the person has left
        )
        user.employee_record = employee
        user.save(update_fields=["employee_record"])


def backward(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    Department = apps.get_model("accounts", "Department")
    Designation = apps.get_model("accounts", "Designation")
    Employee = apps.get_model("accounts", "Employee")

    for user in User.objects.select_related("employee_record__department", "employee_record__designation"):
        record = user.employee_record
        if record is not None:
            user.department = record.department.name if record.department_id else ""
            user.designation = record.designation.title if record.designation_id else ""
        user.employee_record = None
        user.save(update_fields=["department", "designation", "employee_record"])
    Employee.objects.update(reports_to=None)
    Employee.objects.all().delete()
    Department.objects.update(parent=None)
    Department.objects.all().delete()
    Designation.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_hr_records")]

    operations = [migrations.RunPython(forward, backward)]
