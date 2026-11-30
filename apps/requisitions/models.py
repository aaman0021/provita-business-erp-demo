"""Store requisitions: an employee asks the store for materials, a manager approves, the store issues.

Workflow (WF-8, added in step 6):

    DRAFT --submit--> SUBMITTED --approve--> APPROVED --issue--> PARTIALLY_ISSUED --issue--> ISSUED
      ^                   |                     |                       |
      +----revise---- REJECTED              cancel                   close
"""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.catalog.models import MAX_QUANTITY


class SRStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    PARTIALLY_ISSUED = "PARTIALLY_ISSUED", "Partially issued"
    ISSUED = "ISSUED", "Issued"
    CLOSED = "CLOSED", "Closed (short)"
    CANCELLED = "CANCELLED", "Cancelled"


ISSUABLE_STATUSES = (SRStatus.APPROVED, SRStatus.PARTIALLY_ISSUED)


class StoreRequisition(models.Model):
    sr_number = models.CharField("SR number", max_length=20, unique=True, null=True, blank=True, editable=False)
    # Named created_by so the shared ownership permission rules apply; shown as "Requested by".
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", verbose_name="requested by"
    )
    department = models.CharField(max_length=100)
    purpose = models.CharField(max_length=300)
    required_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=SRStatus.choices, default=SRStatus.DRAFT)

    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status"])]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=SRStatus.values), name="requisitions_sr_status_valid"),
        ]

    def __str__(self):
        return self.sr_number or f"SR (draft #{self.pk})"

    @property
    def has_issues(self) -> bool:
        return self.lines.filter(quantity_issued__gt=0).exists()


class RequisitionLine(models.Model):
    requisition = models.ForeignKey(StoreRequisition, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="requisition_lines")
    quantity_requested = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    quantity_issued = models.PositiveIntegerField(default=0)
    remarks = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["requisition", "product"], name="requisitions_line_product_once"),
            models.CheckConstraint(condition=Q(quantity_requested__gt=0), name="requisitions_line_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(quantity_issued__lte=F("quantity_requested")),
                name="requisitions_line_issued_lte_requested",
            ),
        ]

    def __str__(self):
        return f"{self.product.sku} × {self.quantity_requested}"

    @property
    def outstanding(self) -> int:
        return self.quantity_requested - self.quantity_issued


class StoreIssue(models.Model):
    """Goods handed out by the store against an approved requisition. Posted to stock when saved."""

    issue_number = models.CharField("Issue number", max_length=20, unique=True, null=True, blank=True, editable=False)
    requisition = models.ForeignKey(StoreRequisition, on_delete=models.PROTECT, related_name="issues")
    issued_date = models.DateField()
    remarks = models.TextField(blank=True)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.issue_number or f"Issue #{self.pk}"

    @property
    def total_quantity(self) -> int:
        return sum(line.quantity for line in self.lines.all())


class StoreIssueLine(models.Model):
    issue = models.ForeignKey(StoreIssue, on_delete=models.CASCADE, related_name="lines")
    requisition_line = models.ForeignKey(RequisitionLine, on_delete=models.PROTECT, related_name="issue_lines")
    quantity = models.PositiveIntegerField()
    stock_movement = models.OneToOneField(
        "inventory.StockMovement", on_delete=models.PROTECT, related_name="store_issue_line"
    )

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="requisitions_issue_line_qty_gt_0")]

    def __str__(self):
        return f"{self.requisition_line.product.sku} × {self.quantity}"
