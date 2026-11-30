"""Human-readable document numbers such as PO-2026-00012, assigned right after the first save."""

from django.utils import timezone


def assign_number(instance, field: str, prefix: str) -> str:
    """Set `<prefix>-<year>-<pk:05d>` on `instance.<field>` (instance must already have a pk)."""
    year = timezone.localdate().year
    number = f"{prefix}-{year}-{instance.pk:05d}"
    type(instance).objects.filter(pk=instance.pk).update(**{field: number})
    setattr(instance, field, number)
    return number
