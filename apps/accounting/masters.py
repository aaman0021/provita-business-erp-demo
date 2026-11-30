"""Accounting master screens (simple-master framework): bank account types, voucher types, account
groups and the chart of accounts."""

from apps.core.crud import Col, Master, register

from .models import Account, AccountGroup, BankAccountType, VoucherType
from .services import ensure_chart


class AccountingMaster(Master):
    accent = "emerald"
    module_key, module_name = "accounting", "Accounting"
    view_permission = "accounting.view"
    manage_permission = "accounting.manage"


@register
class BankAccountTypeMaster(AccountingMaster):
    key = "bank_account_type"
    model = BankAccountType
    title = "Bank account types"
    noun, noun_plural = "bank account type", "bank account types"
    description = "Kinds of bank account: current, savings, short-term deposit…"
    icon = "bi-credit-card-2-front"
    fields = ("code", "name")
    columns = (Col("code", "Code", "code"), Col("name", "Name"))
    search_fields = ("code", "name")

    def deactivation_blockers(self, kind):
        used = kind.accounts.filter(is_active=True).count()
        return [f"{used} active bank account(s) use '{kind}'."] if used else []


@register
class VoucherTypeMaster(AccountingMaster):
    key = "voucher_type"
    model = VoucherType
    title = "GL voucher types"
    noun, noun_plural = "voucher type", "voucher types"
    description = (
        "Journal, payment, receipt and contra vouchers, each with its own number prefix. "
        "SJ (system journal) is used by business documents."
    )
    icon = "bi-card-list"
    fields = ("code", "name", "nature", "prefix")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Name"),
        Col("get_nature_display", "Nature"),
        Col("prefix", "Prefix", "code"),
    )
    search_fields = ("code", "name")
    ordering = ("code",)

    def queryset(self):
        ensure_chart()
        return super().queryset()

    def deactivation_blockers(self, kind):
        return (
            ["The system journal is used by business documents and cannot be deactivated."] if kind.code == "SJ" else []
        )


@register
class AccountGroupMaster(AccountingMaster):
    key = "account_group"
    model = AccountGroup
    title = "Account groups"
    noun, noun_plural = "account group", "account groups"
    description = (
        "Groups of the chart of accounts. "
        "The group decides the account type (asset, liability, equity, income, expense)."
    )
    icon = "bi-diagram-3"
    fields = ("code", "name", "account_type")
    columns = (Col("code", "Code", "code"), Col("name", "Name"), Col("get_account_type_display", "Type"))
    search_fields = ("code", "name")
    ordering = ("code",)

    def queryset(self):
        ensure_chart()
        return super().queryset()

    def deactivation_blockers(self, group):
        active = group.accounts.filter(is_active=True).count()
        return [f"'{group}' still has {active} active account(s)."] if active else []


@register
class AccountMaster(AccountingMaster):
    key = "account"
    model = Account
    title = "Charts Of Accounts"
    noun, noun_plural = "account", "accounts"
    description = (
        "Ledger accounts by group. Control accounts (inventory, payables, receivables, "
        "goods received not invoiced) are "
        "posted only by their documents. Bank and cash accounts are used for payments."
    )
    icon = "bi-diagram-3-fill"
    fields = ("code", "name", "group", "is_control", "is_bank", "bank", "bank_account_type", "account_number")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Account"),
        Col("group.name", "Group", wide_only=True),
        Col("group.get_account_type_display", "Type"),
        Col("is_control", "Control", "bool"),
        Col("is_bank", "Bank / cash", "bool"),
        Col("balance", "Balance (৳)", "num"),
    )
    search_fields = ("code", "name", "group__name", "account_number")
    ordering = ("code",)
    select_related = ("group",)

    def queryset(self):
        ensure_chart()
        return super().queryset()

    def deactivation_blockers(self, acc):
        reasons = []
        if acc.is_system:
            reasons.append(f"{acc} is used by the system postings and cannot be deactivated.")
        if acc.balance():
            reasons.append(f"{acc} has a balance of {acc.balance():,.2f}. Move it to another account first.")
        return reasons
