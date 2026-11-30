"""Banks, terms & conditions and sales people — built with the simple-master framework."""

from django import forms

from apps.accounts.models import DEFAULT_APPROVAL_RULES, WORKING_STATUSES, ApprovalPolicy, Employee
from apps.core.crud import Col, Master, register

from .models import Bank, SalesPerson, TermsAndConditions


@register
class BankMaster(Master):
    key = "bank"
    model = Bank
    title = "Banks"
    noun, noun_plural = "bank branch", "bank branches"
    description = "Banks and branches used for company accounts and payments."
    icon = "bi-bank"
    view_permission = "master.view"
    manage_permission = "master.manage"
    fields = ("code", "name", "branch", "routing_number", "swift_code", "address")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Bank"),
        Col("branch", "Branch"),
        Col("routing_number", "Routing no.", wide_only=True),
        Col("swift_code", "SWIFT", wide_only=True),
    )
    search_fields = ("code", "name", "branch", "routing_number")
    ordering = ("name", "branch")


@register
class TermsMaster(Master):
    key = "terms"
    model = TermsAndConditions
    title = "Terms & Conditions"
    noun, noun_plural = "terms", "terms"
    description = "Reusable terms for purchase orders and sales documents."
    icon = "bi-file-earmark-text"
    view_permission = "master.view"
    manage_permission = "master.manage"
    fields = ("title", "applies_to", "body")
    widgets = {"body": forms.Textarea(attrs={"rows": 8})}
    columns = (
        Col("title", "Title"),
        Col("get_applies_to_display", "Used on"),
        Col("body", "Text", "long", wide_only=True),
    )
    search_fields = ("title", "body")
    ordering = ("title",)


@register
class SalesPersonMaster(Master):
    key = "sales_person"
    model = SalesPerson
    title = "Sales people"
    noun, noun_plural = "sales person", "sales people"
    description = "Sales officers with their territory and monthly target. Each is an employee record (HRM)."
    icon = "bi-person-workspace"
    view_permission = "sales_person.view"
    manage_permission = "sales_person.manage"
    fields = ("employee", "territory", "monthly_target")
    columns = (
        Col("employee.employee_id", "Employee ID", "code"),
        Col("employee.full_name", "Name"),
        Col("employee.designation", "Designation", wide_only=True),
        Col("territory", "Territory"),
        Col("monthly_target", "Monthly target (৳)", "num"),
    )
    search_fields = ("employee__full_name", "employee__employee_id", "territory")
    ordering = ("employee__full_name",)
    select_related = ("employee__designation",)

    def form_class(self):
        base = super().form_class()

        class SalesPersonForm(base):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                people = Employee.objects.filter(status__in=WORKING_STATUSES)
                if self.instance.pk:
                    people = people | Employee.objects.filter(pk=self.instance.employee_id)
                self.fields["employee"].queryset = people.order_by("full_name")

        return SalesPersonForm


# Administration → Approval Policies (here, not in accounts: the framework is a layer above accounts)


@register
class ApprovalPolicyMaster(Master):
    key = "approval_policy"
    model = ApprovalPolicy
    title = "Approval policies"
    noun, noun_plural = "approval policy", "approval policies"
    description = (
        "Who approves which documents, and from which value. Without an active policy the built-in default "
        "applies: stock damage needs a Manager, stock transfers need no approval. Approvers never approve "
        "their own documents (Administrators exempt)."
    )
    icon = "bi-diagram-2"
    accent = "slate"
    module_key, module_name = "administration", "Administration"
    view_permission = manage_permission = "approval_policy.manage"
    fields = ("document_type", "requires_approval", "approver_role", "min_value", "note")
    columns = (
        Col("get_document_type_display", "Document"),
        Col("requires_approval", "Needs approval", "bool"),
        Col("get_approver_role_display", "Approver"),
        Col("min_value", "From value (৳)", "num"),
        Col("note", "Note", "long", wide_only=True),
    )
    search_fields = ("document_type", "note")
    ordering = ("document_type",)

    defaults = DEFAULT_APPROVAL_RULES
