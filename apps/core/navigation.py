"""Sidebar navigation: every module the user may open, grouped by section, with its menus, the
active page and "needs action" badges.

Built from the module registry (apps/core/modules.py), so the sidebar, the dashboard launcher and
the module pages always agree. Planned menus are listed greyed out ("Soon") and are not links. Badge
counts come from providers that each business app registers (apps/core/registry.py) — core does not
import business apps. Providers use at most three small queries per page in total.
"""

from django.urls import reverse

from .modules import MODULES, all_menus_for, module_visible
from .registry import badge_counts

# Badge colour per menu: "warn" for stock problems, "action" for work waiting for someone.
BADGE_STYLE = {"inventory:stock_levels": "warn"}


def build_nav(user, path: str, active_module: str = "") -> list[dict]:
    """Return the sidebar tree for `user` on the page `path`."""
    if user is None or not user.is_authenticated:
        return []
    counts = badge_counts(user)
    tree = []
    best_len, best_item, best_group = 0, None, None

    for module in MODULES:
        if not module_visible(user, module):
            continue
        group = {
            "key": module.key,
            "name": module.name,
            "icon": module.icon,
            "accent": module.accent,
            "section": module.section,
            "url": reverse("core:module", args=[module.key]),
            "items": [],
            "badge": 0,
            "active": module.key == active_module,
        }
        for menu in all_menus_for(user, module):
            style = BADGE_STYLE.get(menu["url_name"], "action")
            item = {
                "label": menu["label"],
                "icon": menu["icon"],
                "url": menu["url"],
                "soon": menu["soon"],
                "badge": counts.get(menu["url_name"], 0) if menu["url_name"] else 0,
                "badge_style": style,
                "active": False,
            }
            group["items"].append(item)
            if style != "warn":
                group["badge"] += item["badge"]
            if item["soon"]:
                continue
            # The menu whose URL is the longest prefix of the current path is the active one. When two
            # modules link to the same page (e.g. Procurement Report), the module being used wins.
            length = max((len(u) for u in [item["url"], *menu["cover_urls"]] if path.startswith(u)), default=0)
            if length > best_len or (length and length == best_len and module.key == active_module):
                best_len, best_item, best_group = length, item, group
        tree.append(group)

    if best_item is not None:
        best_item["active"] = True
        best_group["active"] = True
    return tree
