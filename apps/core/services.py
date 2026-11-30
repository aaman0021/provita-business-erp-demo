"""Small helpers shared by the module services (create/update/deactivate with an audit trail)."""

from apps.audit.models import Action
from apps.audit.services import diff, log_activity, snapshot


def apply_changes(instance, data: dict, fields) -> dict:
    """Copy allowed `fields` from `data` onto `instance`; return {field: [old, new]} for changed ones."""
    before = snapshot(instance, fields)
    for field in fields:
        if field in data:
            setattr(instance, field, data[field])
    return diff(before, snapshot(instance, fields))


def set_active_with_log(*, actor, instance, active: bool, request=None):
    """Activate/deactivate a record (never delete it) and write DEACTIVATE/REACTIVATE to the log."""
    if instance.is_active == active:
        return instance
    instance.is_active = active
    instance.save(update_fields=["is_active", "updated_at"])
    log_activity(
        actor=actor,
        action=Action.REACTIVATE if active else Action.DEACTIVATE,
        entity=instance,
        changes={"is_active": [str(not active), str(active)]},
        request=request,
    )
    return instance
