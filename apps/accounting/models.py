"""Double-entry accounting (week 2 of the structure plan, plan §5.2).

* Chart of accounts: groups and ledger accounts of five types.
* Vouchers: lines with a debit or a credit; a voucher can be posted only when debits = credits.
  Posted vouchers are never changed or deleted: a mistake is corrected by a reversal voucher.
* System vouchers are posted by the business documents (goods receipts, purchase invoices, supplier
  payments, deliveries, sales invoices) through services.post_system_voucher (decision D16).
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q, Sum
from django.db.models.functions import Lower

CODE = RegexValidator(r"^[A-Z0-9][A-Z0-9-]{0,19}$", "Use capital letters, digits and '-' only.")
ZERO = Decimal("0.00")


class AccountType(models.TextChoices):
    ASSET = "ASSET", "Asset"
    LIABILITY = "LIABILITY", "Liability"
    EQUITY = "EQUITY", "Equity"
    INCOME = "INCOME", "Income"
    EXPENSE = "EXPENSE", "Expense"


# Accounts whose balance is normally on the debit side (the others: credit).
DEBIT_NATURE = frozenset({AccountType.ASSET, AccountType.EXPENSE})


class BankAccountType(models.Model):
    code = models.CharField(
        max_length=20, unique=True, validators=[CODE], error_messages={"unique": "This code is already used."}
    )
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="accounting_bankaccounttype_name_ci",
                violation_error_message="This name is already used.",
            ),
        ]

    def __str__(self):
        return self.name


class AccountGroup(models.Model):
    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[CODE],
        error_messages={"unique": "Another group already uses this code."},
    )
    name = models.CharField(max_length=100)
    account_type = models.CharField("Type", max_length=10, choices=AccountType.choices)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"), name="accounting_group_name_ci", violation_error_message="Another group has this name."
            ),
            models.CheckConstraint(
                condition=Q(account_type__in=AccountType.values), name="accounting_group_type_valid"
            ),
        ]

    def __str__(self):
        return f"{self.code} {self.name}"


class Account(models.Model):
    """A ledger account. Its type comes from its group. Control accounts (inventory, payables,
    receivables…) take only system postings; they cannot be used on a manual voucher."""

    code = models.CharField(
        max_length=20,
        unique=True,
        validators=[CODE],
        error_messages={"unique": "Another account already uses this code."},
    )
    name = models.CharField(max_length=150)
    group = models.ForeignKey(AccountGroup, on_delete=models.PROTECT, related_name="accounts")
    is_control = models.BooleanField(
        "Control account",
        default=False,
        help_text="Posted only by the system (e.g. payables); not allowed on manual vouchers.",
    )
    is_system = models.BooleanField(default=False, editable=False)
    # Bank accounts
    is_bank = models.BooleanField("Bank or cash account", default=False)
    bank = models.ForeignKey(
        "masterdata.Bank", null=True, blank=True, on_delete=models.PROTECT, related_name="accounts"
    )
    bank_account_type = models.ForeignKey(
        BankAccountType, null=True, blank=True, on_delete=models.PROTECT, related_name="accounts"
    )
    account_number = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="accounting_account_name_ci",
                violation_error_message="Another account has this name.",
            ),
        ]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def account_type(self) -> str:
        return self.group.account_type

    def balance(self, up_to=None) -> Decimal:
        """Posted balance on the account's normal side (positive = normal)."""
        lines = VoucherLine.objects.filter(account=self, voucher__status__in=POSTED_STATUSES)
        if up_to:
            lines = lines.filter(voucher__voucher_date__lte=up_to)
        sums = lines.aggregate(dr=Sum("debit"), cr=Sum("credit"))
        dr, cr = sums["dr"] or ZERO, sums["cr"] or ZERO
        return dr - cr if self.group.account_type in DEBIT_NATURE else cr - dr


class VoucherNature(models.TextChoices):
    JOURNAL = "JOURNAL", "Journal"
    PAYMENT = "PAYMENT", "Payment"
    RECEIPT = "RECEIPT", "Receipt"
    CONTRA = "CONTRA", "Contra (bank / cash transfer)"


class VoucherType(models.Model):
    code = models.CharField(
        max_length=10, unique=True, validators=[CODE], error_messages={"unique": "This code is already used."}
    )
    name = models.CharField(max_length=100)
    nature = models.CharField(max_length=10, choices=VoucherNature.choices, default=VoucherNature.JOURNAL)
    prefix = models.CharField(
        "Number prefix", max_length=6, validators=[CODE], help_text="Voucher numbers look like PREFIX-2026-00001."
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="accounting_vouchertype_name_ci",
                violation_error_message="This name is already used.",
            ),
            models.CheckConstraint(
                condition=Q(nature__in=VoucherNature.values), name="accounting_vouchertype_nature_valid"
            ),
        ]

    def __str__(self):
        return f"{self.code} – {self.name}"


class VoucherStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    POSTED = "POSTED", "Posted"
    REVERSED = "REVERSED", "Reversed"


# A reversed voucher stays in the books together with its reversal (they cancel out).
POSTED_STATUSES = (VoucherStatus.POSTED, VoucherStatus.REVERSED)


class VoucherSource(models.TextChoices):
    MANUAL = "MANUAL", "Manual"
    GOODS_RECEIPT = "GOODS_RECEIPT", "Goods receipt"
    STOCK = "STOCK", "Stock movement"
    PURCHASE_INVOICE = "PURCHASE_INVOICE", "Purchase invoice"
    SUPPLIER_PAYMENT = "SUPPLIER_PAYMENT", "Supplier payment"
    DELIVERY = "DELIVERY", "Delivery (cost of goods sold)"
    SALES_INVOICE = "SALES_INVOICE", "Sales invoice"
    MONEY_RECEIPT = "MONEY_RECEIPT", "Money receipt"
    TRANSPORT = "TRANSPORT", "Transport cost"
    REVERSAL = "REVERSAL", "Reversal"


class VoucherQuerySet(models.QuerySet):
    def posted(self):
        return self.filter(status__in=POSTED_STATUSES)


class Voucher(models.Model):
    number = models.CharField(max_length=24, unique=True, null=True, blank=True, editable=False)
    voucher_type = models.ForeignKey(VoucherType, on_delete=models.PROTECT, related_name="vouchers")
    voucher_date = models.DateField("Date")
    narration = models.CharField(max_length=500)
    status = models.CharField(max_length=10, choices=VoucherStatus.choices, default=VoucherStatus.DRAFT)
    source = models.CharField(max_length=20, choices=VoucherSource.choices, default=VoucherSource.MANUAL)
    source_ref = models.CharField("Source document", max_length=40, blank=True)
    reversal_of = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    objects = VoucherQuerySet.as_manager()

    class Meta:
        ordering = ["-voucher_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=VoucherStatus.values), name="accounting_voucher_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(source__in=VoucherSource.values), name="accounting_voucher_source_valid"
            ),
        ]

    def __str__(self):
        return self.number or f"Draft voucher #{self.pk}"

    def totals(self) -> tuple[Decimal, Decimal]:
        sums = self.lines.aggregate(dr=Sum("debit"), cr=Sum("credit"))
        return sums["dr"] or ZERO, sums["cr"] or ZERO


class VoucherLine(models.Model):
    voucher = models.ForeignKey(Voucher, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO, validators=[MinValueValidator(ZERO)])
    credit = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO, validators=[MinValueValidator(ZERO)])
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(debit__gte=0) & Q(credit__gte=0), name="accounting_line_not_negative"),
            # Exactly one side per line.
            models.CheckConstraint(
                condition=(Q(debit__gt=0) & Q(credit=0)) | (Q(debit=0) & Q(credit__gt=0)),
                name="accounting_line_one_side",
            ),
        ]

    def __str__(self):
        side = f"Dr {self.debit}" if self.debit else f"Cr {self.credit}"
        return f"{self.account.code} {side}"
