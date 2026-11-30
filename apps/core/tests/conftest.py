from dataclasses import replace

import pytest


@pytest.fixture
def planned_menu(monkeypatch):
    """Add a planned ("Coming soon") menu to Transportation for one test.

    Since week 3 every menu of the owner's structure is built, so the "coming soon" behaviour (still used
    for any future menu) is tested with this injected menu instead of a real one.
    """
    from apps.core import modules, navigation

    target = modules.MODULES_BY_KEY["transportation"]
    menu = modules.Menu("Fleet tracking", "GPS tracking of vehicles (planned)", "bi-broadcast", "transport.view")
    patched = replace(target, menus=(*target.menus, menu))
    new_modules = tuple(patched if m.key == target.key else m for m in modules.MODULES)
    monkeypatch.setattr(modules, "MODULES", new_modules)
    monkeypatch.setattr(navigation, "MODULES", new_modules)
    monkeypatch.setitem(modules.MODULES_BY_KEY, target.key, patched)
    return menu
