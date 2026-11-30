"""Master screens of the catalog app built with the simple-master framework (apps/core/crud.py)."""

from apps.core.crud import Col, Master, register

from .models import ItemGroup


@register
class ItemGroupMaster(Master):
    key = "item_group"
    model = ItemGroup
    title = "Item groups"
    noun, noun_plural = "item group", "item groups"
    description = (
        "The top level of the item structure (e.g. Feed, Day-old chicks, Medicine). "
        "Each item category belongs to a group."
    )
    icon = "bi-diagram-3"
    accent = "teal"
    view_permission = "master.view"
    manage_permission = "master.manage"
    fields = ("code", "name", "description")
    columns = (
        Col("code", "Code", "code"),
        Col("name", "Name"),
        Col("description", "Description", "long", wide_only=True),
    )
    search_fields = ("code", "name")

    def deactivation_blockers(self, group):
        active = group.categories.filter(is_active=True).count()
        return (
            [
                f"'{group}' still has {active} active categor{'y' if active == 1 else 'ies'}. "
                "Move or deactivate them first."
            ]
            if active
            else []
        )
