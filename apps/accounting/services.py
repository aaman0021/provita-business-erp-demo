"""Accounting services: the chart of accounts, manual vouchers (draft → posted → reversed) and the
system vouchers posted by business documents (decision D16).

Rules
* A voucher is posted only when it has at least two lines and debits = credits > 0.
* Maker–checker (D15): nobody posts a voucher they created — no exemption, not even Administrators.
* Posted vouchers are never edited or deleted; a manual voucher is corrected by a reversal voucher.
* Control accounts (inventory, payables, receivables, goods received not invoiced) cannot be used on
  manual vouchers; only the documents that own them post to them.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import ensure_can
from apps.audit.models import Action
from apps.audit.services import log_activity
from apps.core.exceptions import BusinessRuleError

from .models import (
    ZERO,
    Account,
    AccountGroup,
    AccountType,
    Voucher,
    VoucherLine,
    VoucherNature,
    VoucherSource,
    VoucherStatus,
    VoucherType,
)

# --- The built-in chart (created on first use, like the Main Warehouse) ---------------------------

SYSTEM_GROUPS = [
    ("1000", "Current assets", AccountType.ASSET),
    ("2000", "Current liabilities", AccountType.LIABILITY),
    ("3000", "Equity", AccountType.EQUITY),
    ("4000", "Revenue", AccountType.INCOME),
    ("5000", "Cost of sales", AccountType.EXPENSE),
    ("6000", "Operating expenses", AccountType.EXPENSE),
]
CASH, BANK, RECEIVABLE, INVENTORY = "1110", "1120", "1200", "1300"
PAYABLE, GRNI, CAPITAL = "2100", "2200", "3100"
SALES_FEED, SALES_DOC, COGS = "4100", "4200", "5100"
STOCK_LOSSES, CONSUMPTION, STOCK_ADJUSTMENTS = "6100", "6200", "6300"
TRANSPORT_COSTS, VEHICLE_RENT = "6400", "6500"
SYSTEM_ACCOUNTS = [
    # code, name, group, control, bank/cash
    (CASH, "Cash in hand", "1000", False, True),
    (BANK, "Main bank account", "1000", False, True),
    (RECEIVABLE, "Accounts receivable", "1000", True, False),
    (INVENTORY, "Inventory", "1000", True, False),
    (PAYABLE, "Accounts payable", "2000", True, False),
    (GRNI, "Goods received not invoiced", "2000", True, False),
    (CAPITAL, "Owner's capital", "3000", False, False),
    (SALES_FEED, "Sales — feed", "4000", False, False),
    (SALES_DOC, "Sales — day-old chicks", "4000", False, False),
    (COGS, "Cost of goods sold", "5000", False, False),
    (STOCK_LOSSES, "Stock losses (damage and expiry)", "6000", False, False),
    (CONSUMPTION, "Store consumption", "6000", False, False),
    (STOCK_ADJUSTMENTS, "Stock count adjustments", "6000", False, False),
    (TRANSPORT_COSTS, "Transport costs (fuel, tolls, repairs, trip bills)", "6000", False, False),
    (VEHICLE_RENT, "Vehicle rent", "6000", False, False),
]
SYSTEM_VOUCHER_TYPES = [
    ("JV", "Journal voucher", VoucherNature.JOURNAL, "JV"),
    ("PV", "Payment voucher", VoucherNature.PAYMENT, "PV"),
    ("RV", "Receipt voucher", VoucherNature.RECEIPT, "RV"),
    ("CV", "Contra voucher", VoucherNature.CONTRA, "CV"),
    ("SJ", "System journal", VoucherNature.JOURNAL, "SJ"),
]


def ensure_chart() -> None:
    """Create the built-in groups, accounts and voucher types that do not exist yet (idempotent)."""
    groups = {}
    for code, name, kind in SYSTEM_GROUPS:
        groups[code], _ = AccountGroup.objects.get_or_create(code=code, defaults={"name": name, "account_type": kind})
    for code, name, group, control, bank in SYSTEM_ACCOUNTS:
        Account.objects.get_or_create(
            code=code,
            defaults={"name": name, "group": groups[group], "is_control": control, "is_bank": bank, "is_system": True},
        )
    for code, name, nature, prefix in SYSTEM_VOUCHER_TYPES:
        VoucherType.objects.get_or_create(code=code, defaults={"name": name, "nature": nature, "prefix": prefix})


def account(code: str) -> Account:
    if not Account.objects.filter(code=code).exists():
        ensure_chart()
    return Account.objects.get(code=code)


def _number(voucher: Voucher) -> None:
    year = timezone.localdate().year
    number = f"{voucher.voucher_type.prefix}-{year}-{voucher.pk:05d}"
    Voucher.objects.filter(pk=voucher.pk).update(number=number)
    voucher.number = number


# --- Validation ------------------------------------------------------------------------------------


def _clean_lines(lines: list[dict], *, manual: bool) -> list[dict]:
    clean = []
    for line in lines:
        acc = line["account"]
        debit = Decimal(line.get("debit") or 0).quantize(Decimal("0.01"))
        credit = Decimal(line.get("credit") or 0).quantize(Decimal("0.01"))
        if debit < 0 or credit < 0:
            raise BusinessRuleError("Amounts cannot be negative.")
        if (debit > 0) == (credit > 0):
            raise BusinessRuleError(f"{acc}: enter either a debit or a credit on each line.")
        if not acc.is_active:
            raise BusinessRuleError(f"{acc} is inactive.")
        if manual and acc.is_control:
            raise BusinessRuleError(f"{acc} is a control account: only its documents post to it.")
        clean.append(
            {"account": acc, "debit": debit, "credit": credit, "description": (line.get("description") or "")[:255]}
        )
    if len(clean) < 2:
        raise BusinessRuleError("A voucher needs at least two lines.")
    debit, credit = sum(x["debit"] for x in clean), sum(x["credit"] for x in clean)
    if debit != credit:
        raise BusinessRuleError(f"Debits ({debit:,.2f}) and credits ({credit:,.2f}) must be equal.")
    if debit == 0:
        raise BusinessRuleError("The voucher total cannot be zero.")
    return clean


# --- Manual vouchers --------------------------------------------------------------------------------


@transaction.atomic
def create_voucher(*, actor, voucher_type, voucher_date, narration, lines, request=None) -> Voucher:
    ensure_can(actor, "voucher.create")
    if not voucher_type.is_active:
        raise BusinessRuleError(f"{voucher_type} is inactive.")
    clean = _clean_lines(lines, manual=True)
    voucher = Voucher.objects.create(
        voucher_type=voucher_type, voucher_date=voucher_date, narration=narration.strip(), created_by=actor
    )
    for line in clean:
        VoucherLine.objects.create(voucher=voucher, **line)
    _number(voucher)
    log_activity(actor=actor, action=Action.CREATE, entity=voucher, request=request)
    return voucher


def _lock(voucher) -> Voucher:
    return Voucher.objects.select_for_update().get(pk=voucher.pk)


@transaction.atomic
def post_voucher(*, actor, voucher, request=None) -> Voucher:
    ensure_can(actor, "voucher.post")
    voucher = _lock(voucher)
    if voucher.status != VoucherStatus.DRAFT:
        raise BusinessRuleError(f"{voucher} is {voucher.get_status_display().lower()} already.")
    if voucher.created_by_id == actor.pk:
        raise BusinessRuleError("Another person must post this voucher (maker–checker, D15).")
    # Re-check at posting time: an account may have been deactivated since the draft was saved.
    current = [
        {"account": line.account, "debit": line.debit, "credit": line.credit, "description": line.description}
        for line in voucher.lines.select_related("account")
    ]
    _clean_lines(current, manual=voucher.source == VoucherSource.MANUAL)
    voucher.status, voucher.posted_by, voucher.posted_at = VoucherStatus.POSTED, actor, timezone.now()
    voucher.save(update_fields=["status", "posted_by", "posted_at"])
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=voucher,
        changes={"status": [VoucherStatus.DRAFT, VoucherStatus.POSTED]},
        request=request,
    )
    return voucher


@transaction.atomic
def delete_draft(*, actor, voucher, request=None) -> None:
    ensure_can(actor, "voucher.create")
    voucher = _lock(voucher)
    if voucher.status != VoucherStatus.DRAFT:
        raise BusinessRuleError("Only draft vouchers can be deleted; posted ones are reversed.")
    if voucher.created_by_id != actor.pk and not actor.is_admin:
        raise BusinessRuleError("Only the person who created a draft (or an Administrator) can delete it.")
    log_activity(actor=actor, action=Action.DELETE, entity=voucher, request=request)
    voucher.delete()


@transaction.atomic
def reverse_voucher(*, actor, voucher, reason: str, request=None) -> Voucher:
    """Cancel a posted manual voucher with an opposite voucher (debits and credits swapped)."""
    ensure_can(actor, "voucher.reverse")
    voucher = _lock(voucher)
    if voucher.status != VoucherStatus.POSTED:
        raise BusinessRuleError(
            f"Only posted vouchers can be reversed; {voucher} is {voucher.get_status_display().lower()}."
        )
    if voucher.source != VoucherSource.MANUAL:
        raise BusinessRuleError("System vouchers are corrected through their own documents, not reversed here.")
    reason = (reason or "").strip()
    if not reason:
        raise BusinessRuleError("Please give a reason for the reversal.")
    reversal = Voucher.objects.create(
        voucher_type=voucher.voucher_type,
        voucher_date=timezone.localdate(),
        narration=f"Reversal of {voucher.number}: {reason}"[:500],
        source=VoucherSource.REVERSAL,
        source_ref=voucher.number,
        reversal_of=voucher,
        status=VoucherStatus.POSTED,
        created_by=actor,
        posted_by=actor,
        posted_at=timezone.now(),
    )
    for line in voucher.lines.all():
        VoucherLine.objects.create(
            voucher=reversal, account=line.account, debit=line.credit, credit=line.debit, description=line.description
        )
    _number(reversal)
    voucher.status = VoucherStatus.REVERSED
    voucher.save(update_fields=["status"])
    log_activity(
        actor=actor,
        action=Action.UPDATE,
        entity=voucher,
        changes={"status": [VoucherStatus.POSTED, VoucherStatus.REVERSED], "reversal": ["", reversal.number]},
        request=request,
    )
    return reversal


# --- System vouchers ---------------------------------------------------------------------------------


def post_system_voucher(*, actor, source: str, source_ref: str, narration: str, lines: list[tuple], voucher_date=None):
    """Post a balanced voucher for a business document, in the caller's transaction.

    `lines`: (account code, debit, credit, description). Lines with no amount are dropped; if nothing
    is left (e.g. a zero-cost item) no voucher is posted and None is returned."""
    entries = [
        {"account": account(code), "debit": Decimal(dr or 0), "credit": Decimal(cr or 0), "description": desc}
        for code, dr, cr, desc in lines
        if (dr or 0) or (cr or 0)
    ]
    if not entries:
        return None
    clean = _clean_lines(entries, manual=False)
    voucher = Voucher.objects.create(
        voucher_type=_system_type(),
        voucher_date=voucher_date or timezone.localdate(),
        narration=narration[:500],
        source=source,
        source_ref=source_ref[:40],
        status=VoucherStatus.POSTED,
        created_by=actor,
        posted_by=actor,
        posted_at=timezone.now(),
    )
    for line in clean:
        VoucherLine.objects.create(voucher=voucher, **line)
    _number(voucher)
    return voucher


def _system_type() -> VoucherType:
    if not VoucherType.objects.filter(code="SJ").exists():
        ensure_chart()
    return VoucherType.objects.get(code="SJ")


def trial_balance(up_to=None) -> list[dict]:
    """Every account with posted activity: debit and credit totals and the closing balance."""
    from django.db.models import Sum

    lines = VoucherLine.objects.filter(voucher__status__in=(VoucherStatus.POSTED, VoucherStatus.REVERSED))
    if up_to:
        lines = lines.filter(voucher__voucher_date__lte=up_to)
    rows = []
    for row in lines.values("account").annotate(dr=Sum("debit"), cr=Sum("credit")).order_by("account__code"):
        acc = Account.objects.select_related("group").get(pk=row["account"])
        net = (row["dr"] or ZERO) - (row["cr"] or ZERO)
        rows.append({"account": acc, "debit": net if net > 0 else ZERO, "credit": -net if net < 0 else ZERO})
    return rows
