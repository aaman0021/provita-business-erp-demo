"""Extension points that let business apps plug into the shell without `core` importing them.

* Overview sections: blocks of KPIs / work lists shown on a module's landing page
  (`/modules/<key>/`). Registered by the app that owns the data.
* Badge providers: "needs action" counts shown next to sidebar menus.

Apps register in their `AppConfig.ready()` (see e.g. apps/inventory/overview.py). This keeps the
dependency direction one-way: business apps depend on core, never the other way round
(docs/Enterprise_Upgrade_Plan.md §2.3, §6.3).
"""

from collections.abc import Callable
from dataclasses import dataclass

# A section function receives the request and returns None (nothing to show / no permission) or
# a dict: {"title": str, "template": str, "context": dict}.
SectionFunc = Callable[..., dict | None]
# A badge provider receives the user and returns {menu_url_name: count}.
BadgeFunc = Callable[..., dict[str, int]]


@dataclass(frozen=True)
class _Section:
    module_key: str
    order: int
    func: SectionFunc


_sections: list[_Section] = []
_badge_providers: list[BadgeFunc] = []
# model label ("catalog.Product") -> functions(instance) returning a reason string or None
_deactivation_guards: dict[str, list[Callable]] = {}


def overview_section(module_key: str, order: int = 100):
    """Decorator: register a function as an overview section of `module_key`."""

    def decorator(func: SectionFunc) -> SectionFunc:
        if not any(s.func is func for s in _sections):
            _sections.append(_Section(module_key, order, func))
        return func

    return decorator


def badge_provider(func: BadgeFunc) -> BadgeFunc:
    """Decorator: register a function that returns sidebar badge counts."""
    if func not in _badge_providers:
        _badge_providers.append(func)
    return func


def overview_sections(module_key: str, request) -> list[dict]:
    """Rendered-ready sections for a module page, in order, skipping ones the user may not see."""
    result = []
    for section in sorted((s for s in _sections if s.module_key == module_key), key=lambda s: s.order):
        data = section.func(request)
        if data:
            result.append(data)
    return result


def badge_counts(user) -> dict[str, int]:
    counts: dict[str, int] = {}
    for provider in _badge_providers:
        counts.update(provider(user))
    return counts


def deactivation_guard(model_label: str):
    """Decorator: register a check that can block deactivating a record of `model_label`.

    The check returns a human-readable reason when deactivation must be refused, else None. Lets a
    higher-level app (e.g. purchasing) protect lower-level master data without being imported by it.
    """

    def decorator(func):
        guards = _deactivation_guards.setdefault(model_label, [])
        if func not in guards:
            guards.append(func)
        return func

    return decorator


def deactivation_blockers(instance) -> list[str]:
    label = instance._meta.label
    return [reason for guard in _deactivation_guards.get(label, []) if (reason := guard(instance))]
