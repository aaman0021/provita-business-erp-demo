"""Layering rules (docs/Enterprise_Upgrade_Plan.md §2.3): code may import only from lower levels, so
there are no circular dependencies between Django apps.

`core` has two layers:
* kernel (level 0) — generic helpers every app may use: exceptions, pagination, listing, numbering,
  forms, admin_base, registry.
* services (level 0.75) — shared create/update/deactivate helpers that write the audit log, so they
  sit just above `audit`.
* shell (level 1.5) — the UI shell that needs permissions from `accounts`: dashboard views, module
  registry, sidebar navigation, context processors, template tags. Business apps never import it.

Higher-level apps protect lower-level data through registry hooks (e.g. purchasing registers the BR-09
deactivation guard for products and suppliers) instead of being imported by them.

Tests and migrations are excluded. The demo-data command is the one documented exception: it creates
fictional data for every module on purpose.
"""

import ast
import pathlib

import pytest

APPS = pathlib.Path(__file__).resolve().parent.parent / "apps"

KERNEL = {
    "exceptions",
    "pagination",
    "listing",
    "numbering",
    "forms",
    "admin_base",
    "registry",
    "apps",
    "__init__",
}
LEVEL = {
    "core.kernel": 0,
    "audit": 0.5,
    "core.services": 0.75,
    "accounts": 1,
    "core.shell": 1.5,
    "catalog": 2,
    "suppliers": 2,
    "masterdata": 2,
    "support": 2,  # IT tickets: users and the audit log only
    "accounting": 2.5,  # below inventory and purchasing, which post to it
    "transport": 3,  # posts costs to accounting; distribution (above) books its vehicles
    "inventory": 3,
    "purchasing": 4,
    "requisitions": 4,
    "sales": 4,  # posts to accounting, moves stock out through inventory
    "distribution": 4.5,  # trips carry sales delivery orders on transport vehicles
    # Read-only consumers of every module (Phase 3): nothing imports them.
    "reports": 5,
    "api": 5,
}
EXEMPT = {"core/management/commands/seed_demo.py"}
ALLOWED_SAME_LEVEL = {("catalog", "suppliers")}  # a product's preferred supplier (master data link)


def layer_of_module(app: str, submodule: str) -> str:
    if app != "core":
        return app
    if submodule == "services":
        return "core.services"
    return "core.kernel" if submodule in KERNEL else "core.shell"


def layer_of_file(rel: str) -> str:
    parts = rel.split("/")
    return layer_of_module(parts[0], parts[1].removesuffix(".py") if len(parts) > 1 else "__init__")


def imported_layers(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "apps" and len(parts) >= 2:
                if len(parts) >= 3:
                    found.add(layer_of_module(parts[1], parts[2]))
                else:  # "from apps.core import registry"
                    found.update(layer_of_module(parts[1], alias.name) for alias in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "apps" and len(parts) >= 2:
                    found.add(layer_of_module(parts[1], parts[2] if len(parts) > 2 else "__init__"))
    return found


def source_files():
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(APPS).as_posix()
        if "/" not in rel or "/tests/" in f"/{rel}" or "/migrations/" in f"/{rel}" or rel in EXEMPT:
            continue
        yield rel, path


@pytest.mark.parametrize("rel, path", list(source_files()), ids=lambda v: v if isinstance(v, str) else "")
def test_no_upward_or_circular_imports(rel, path):
    layer = layer_of_file(rel)
    assert layer in LEVEL, f"New app '{layer}' must be given a level in tests/test_architecture.py"
    for target in imported_layers(path):
        if target == layer or (layer, target) in ALLOWED_SAME_LEVEL:
            continue
        assert target in LEVEL, f"{rel} imports unknown app layer {target}"
        assert LEVEL[target] < LEVEL[layer], f"{rel} ({layer}) imports {target}: not a lower level"


def test_core_shell_does_not_import_business_apps():
    business = {"catalog", "suppliers", "inventory", "purchasing", "requisitions"}
    offenders = {rel: imported_layers(path) & business for rel, path in source_files() if rel.startswith("core/")}
    assert not {rel: layers for rel, layers in offenders.items() if layers}
