"""Append-only activity log (FR-AUD-01, FR-AUD-03, SEC-14)."""

from django.conf import settings
from django.db import models


class Action(models.TextChoices):
    LOGIN = "LOGIN", "Login"
    LOGIN_FAILED = "LOGIN_FAILED", "Login failed"
    LOGOUT = "LOGOUT", "Logout"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED", "Account locked"
    PASSWORD_CHANGE = "PASSWORD_CHANGE", "Password changed"
    PASSWORD_RESET = "PASSWORD_RESET", "Password reset by admin"
    CREATE = "CREATE", "Create"
    UPDATE = "UPDATE", "Update"
    DEACTIVATE = "DEACTIVATE", "Deactivate"
    REACTIVATE = "REACTIVATE", "Reactivate"
    ROLE_CHANGE = "ROLE_CHANGE", "Role change"
    STOCK_ISSUE = "STOCK_ISSUE", "Stock issue"
    STOCK_ADJUST = "STOCK_ADJUST", "Stock adjustment"
    STOCK_TRANSFER = "STOCK_TRANSFER", "Stock transfer"
    PO_SUBMIT = "PO_SUBMIT", "PO submitted"
    PO_APPROVE = "PO_APPROVE", "PO approved"
    PO_REJECT = "PO_REJECT", "PO rejected"
    PO_RECEIVE = "PO_RECEIVE", "PO goods received"
    PO_CLOSE = "PO_CLOSE", "PO closed"
    PO_CANCEL = "PO_CANCEL", "PO cancelled"
    PO_REVISE = "PO_REVISE", "PO reopened for editing"
    DELETE = "DELETE", "Delete (draft)"
    SR_SUBMIT = "SR_SUBMIT", "Requisition submitted"
    SR_APPROVE = "SR_APPROVE", "Requisition approved"
    SR_REJECT = "SR_REJECT", "Requisition rejected"
    SR_REVISE = "SR_REVISE", "Requisition reopened for editing"
    SR_ISSUE = "SR_ISSUE", "Requisition issued"
    SR_CANCEL = "SR_CANCEL", "Requisition cancelled"
    SR_CLOSE = "SR_CLOSE", "Requisition closed"
    EXPORT = "EXPORT", "Export"


# Actions only Administrators may see in the log viewer (doc 03 §3.7).
SECURITY_ACTIONS = {
    Action.LOGIN,
    Action.LOGIN_FAILED,
    Action.LOGOUT,
    Action.ACCOUNT_LOCKED,
    Action.PASSWORD_CHANGE,
    Action.PASSWORD_RESET,
    Action.ROLE_CHANGE,
}


class ImmutableRecordError(Exception):
    """Raised when code tries to change or delete an activity log entry."""


class ActivityLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableRecordError("Activity log entries cannot be changed.")

    def delete(self):
        raise ImmutableRecordError("Activity log entries cannot be deleted.")


class ActivityLog(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    actor_employee_id = models.CharField(max_length=20, blank=True)
    action = models.CharField(max_length=30, choices=Action.choices)
    entity_type = models.CharField(max_length=50, blank=True)
    entity_id = models.CharField(max_length=50, blank=True)
    entity_repr = models.CharField(max_length=200, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = ActivityLogQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["action"]),
        ]

    def __str__(self):
        who = self.actor_employee_id or "anonymous"
        return f"{self.created_at:%Y-%m-%d %H:%M} {who} {self.action} {self.entity_repr}".strip()

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ImmutableRecordError("Activity log entries cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRecordError("Activity log entries cannot be deleted.")
