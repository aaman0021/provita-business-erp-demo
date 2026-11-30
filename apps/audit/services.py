"""Helpers for writing activity log entries. Services call these explicitly."""

from collections.abc import Iterable

from django.db import models

from .models import Action, ActivityLog

# Field names that must never appear in the `changes` column (SEC-15).
SENSITIVE_FIELDS = {"password", "token", "key", "secret"}


def client_ip(request) -> str | None:
    if request is None:
        return None
    return request.META.get("REMOTE_ADDR") or None


def snapshot(instance: models.Model, fields: Iterable[str]) -> dict:
    """Return {field: value-as-string} for the given fields, for building a change diff."""
    data = {}
    for name in fields:
        value = getattr(instance, name)
        if isinstance(value, models.Model):
            value = str(value)
        data[name] = "" if value is None else str(value)
    return data


def diff(before: dict, after: dict) -> dict:
    """Return {field: [old, new]} for fields whose value changed, skipping sensitive fields."""
    return {
        field: [before.get(field), after.get(field)]
        for field in after
        if before.get(field) != after.get(field) and field not in SENSITIVE_FIELDS
    }


def log_activity(
    *,
    actor=None,
    action: Action | str,
    entity: models.Model | None = None,
    changes: dict | None = None,
    request=None,
    actor_employee_id: str = "",
    entity_repr: str = "",
) -> ActivityLog:
    """Write one append-only activity log entry."""
    clean_changes = {k: v for k, v in (changes or {}).items() if k not in SENSITIVE_FIELDS}
    if actor is not None and getattr(actor, "is_authenticated", False):
        actor_employee_id = actor.employee_id
    else:
        actor = None
    return ActivityLog.objects.create(
        actor=actor,
        actor_employee_id=(actor_employee_id or "")[:20],
        action=action,
        entity_type=entity.__class__.__name__ if entity is not None else "",
        entity_id=str(entity.pk) if entity is not None else "",
        entity_repr=(entity_repr or (str(entity) if entity is not None else ""))[:200],
        changes=clean_changes,
        ip_address=client_ip(request),
    )
