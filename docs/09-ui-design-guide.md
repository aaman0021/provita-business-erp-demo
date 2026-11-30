# 09 — UI Design Guide

**Status:** Version 2.1, 2026-11-14. **Visual theme: the warm, colourful Provita theme of 2026-11-11** (the owner's choice: amber background, floating navy sidebar, gradient module tiles, glass cards). Enterprise Upgrade Phase 1 briefly replaced it with a navy/neutral theme (decision D10); the owner reverted that the same day, so the theme was restored and the Phase 1 *components* (table system, status badges, launcher, module overviews, confirm dialog) are now drawn in the warm theme.
**Files:** `static/css/app.css` (tokens and components), `static/js/app.js`, `templates/base.html`, `templates/includes/`, `apps/core/templatetags/erp_tags.py`, `apps/core/modules.py`, `apps/core/navigation.py`, `apps/core/registry.py`.

---

## 1. Principles
1. **Colourful but consistent.** Each module keeps one colour (its tile, sidebar icon and KPI icons); status colours always mean the same thing.
2. **Tables first.** Every list uses the same toolbar → table → footer structure (§4).
3. **One component per job.** Badges, pagination, confirmation dialogs and empty states come from one shared partial or tag each, so every module looks and behaves the same.
4. **Security is server-side.** Hiding a button or a menu is only convenience; every view and service still checks the permission ([doc 03](03-roles-and-permissions.md)).

## 2. Look and feel

| Element | Design |
|---|---|
| Page background | Warm amber gradient (`#fdf6e3 → #f8e2b4 → #efb46a`) |
| Sidebar | Dark navy (`#111827 → #0f172a`), floating with rounded corners; module icons in their tile colours; gold highlight for the active page |
| Page title | Gradient text violet → pink → orange, next to a gradient icon tile |
| Cards, table toolbars and footers | White glass (82 % opacity), 18 px radius, soft warm shadow |
| Table header | Light amber (`rgba(253,239,210,.85)`) with brown text (`#78350f`); rows highlight amber on hover |
| Primary button, active status tab, active page number | Orange gradient (`#f8b23a → #e8830f`) |
| Module tiles (launcher) | Large rounded gradient squares, one colour per module |
| Menu cards (module page) | Mint gradient cards |
| Login page | Brown-orange gradient, glass frame, cream login card on the left, ERP illustration on the right |
| Font / icons | Segoe UI (system font, works offline); Bootstrap Icons 1.11.3 stored locally |

Main tokens in `:root`: `--pv-amber-*`, `--pv-orange-*`, `--pv-navy-*`, `--pv-gold`, `--pv-card`, `--pv-shadow`, `--pv-radius` (18 px), and the status palette `--pv-success / warning / danger / info / neutral` (each with a `-soft` background).

Never hard-code a colour in a template; use a token, a status badge or a module colour class.

### Module colours
One class, `accent-<name>`, gives a block its module colour: it sets `--accent`, `--accent-soft` and `--accent-grad`. Tile, sidebar, banner, KPI icons **and table headings** inside it use that colour. The older `tile-<name>` classes paint the gradient directly and still work.

| # | Module | Class | Colour |
|---|---|---|---|
| 1 | Administration | `accent-slate` | slate `#475569 → #1e293b` |
| 2 | Inventory | `accent-crimson` | crimson `#e11d48 → #9f1239` |
| 3 | Master | `accent-teal` | teal `#06b6d4 → #0e7490` |
| 4 | Accounting | `accent-emerald` | green `#22c55e → #15803d` |
| 5 | Procurement | `accent-amber` | amber `#fbbf24 → #f97316` |
| 6 | Sales | `accent-pink` | pink `#f472b6 → #db2777` |
| 7 | Distribution | `accent-blue` | blue `#3b82f6 → #1d4ed8` |
| 8 | Transportation | `accent-cyan` | cyan `#22d3ee → #0891b2` |
| 9 | Reports | `accent-violet` | violet `#a855f7 → #6d28d9` |
| 10 | IT Support | `accent-navy` | navy `#334155 → #0f172a` |

### Table headings (owner request 2026-11-15)
Every list's column headings are drawn in **the module's colour with white text** (crimson in Inventory, amber in Procurement, teal in Master…), so each module's tables are recognisable at a glance. A table outside any module uses orange. Grouping rows inside a table (e.g. on the Permissions page) use the module's light tint.

### Role badges
Administrator = red gradient, Manager = purple, Inventory Staff = cyan, HR Officer = green, General Employee = grey.

## 3. Status badges (one palette for all modules)

Use the template tag, never a hand-written badge:

```django
{% load erp_tags %}
{% status_badge po.status po.get_status_display %}
```

It renders `<span class="status-badge tone-…" data-status="APPROVED">Approved</span>`. The tone comes from one map, `STATUS_TONES` in `erp_tags.py`:

| Tone | Meaning | Statuses |
|---|---|---|
| `success` (green) | finished well | Active, Approved, Received, Issued, Posted, Delivered, Completed, Resolved, OK, Receipt |
| `warning` (amber) | waiting / partly done / needs attention | Submitted, Pending, Partially received / issued, In transit, In progress, Low, Locked, Adjustment out, Must change password |
| `danger` (red) | refused / failed / urgent | Rejected, Failed, Overdue, Out of stock, Critical |
| `info` (blue) | assigned / informational | Assigned, Planned, Dispatched, Open, Issue, Adjustment in |
| `neutral` (grey) | not started / ended | Draft, Inactive, Cancelled, Closed, Reversed, On hold |

Unknown statuses fall back to `neutral`. The badge always contains text, so status is never shown by colour alone. Role badges (`includes/role_badge.html`) use the same quiet style.

## 4. Table standard (every list page)

```
┌ .table-toolbar ──────────────────────────────────────────────────────┐
│ [icon] Title  (count)        [search] [filters] [Export] [+ New …]   │
├ .status-tabs (optional) ─────────────────────────────────────────────┤
│ All 12 · Draft 3 · Submitted 2 · Approved 4 …                        │
├ .card.table-card ────────────────────────────────────────────────────┤
│ table.data-table: sortable columns, numbers right-aligned, row     │
│ hover, first column pinned on phones, last column = actions (⋯)      │
├ .table-footer (includes/pagination.html) ────────────────────────────┤
│ Showing 1–25 of 132 products     Rows per page [25 ▾]    ‹ 1 2 3 ›    │
└──────────────────────────────────────────────────────────────────────┘
```

| Part | How |
|---|---|
| Toolbar | `<div class="table-toolbar accent-X">` with title, search and buttons |
| Table | `<div class="card table-card accent-X">` → `<table class="table data-table mb-0">` |
| Sorting | `{% sort_th "name" "Name" %}` (allow-listed columns only) |
| Row actions | `<div class="dropdown row-actions">` with the `bi-three-dots` button; menu uses `data-bs-popper-config='{"strategy":"fixed"}'` so it is never cut off by the table |
| Empty state | `<div class="empty-state">` with an icon, a sentence and, if allowed, the "create" button |
| Footer | `{% include "includes/pagination.html" with noun="product" noun_plural="products" %}` — shows the range, total, rows-per-page (10/25/50/100, server-side allow-list) and page links |
| Keeping filters | `{% hidden_query_inputs "per_page" %}` and `{% query_transform page=n %}` keep search and filters when the page or page size changes |

## 5. Page layout

```
┌──────────────┬────────────────────────────────────────────────────────────┐
│ PROVITA      │ [☰] [icon] Gradient page title         [COMPANY] [ROLE]   │
│ BUSINESS ERP ├────────────────────────────────────────────────────────────┤
│ [Find menu…] │  messages                                                  │
│ All modules  │                                                            │
│ PEOPLE       │  page content                                              │
│  Admin…      │                                                            │
│ OPERATIONS   │                                                            │
│  Masters ▾   │                                                            │
│  Inventory ▸ │                                                            │
│  …           │                                                            │
│ [AB] Name ▲  │                                                            │
└──────────────┴────────────────────────────────────────────────────────────┘
```

- **Desktop (≥ 992 px):** the floating navy sidebar is always visible. **Tablet/phone:** it slides in from the left (☰).
- Login page: cream login card on the left, ERP illustration on the right (illustration hidden on phones).

### 5a. Sidebar

| Feature | How it works |
|---|---|
| **Sections** | Modules are grouped under section headings: People, Operations, Finance, Services, Insights. Empty sections are not shown. |
| **Module groups** | Each module the user's role may open, with its menus underneath. The current module is open; others are folded (arrow on the right). |
| **Active page** | The menu whose address best matches the current page (longest prefix) is highlighted, with `aria-current="page"`. |
| **"Needs action" badges** | Numbers on approval / receive / issue menus show waiting documents; an amber number on *Stock on hand* counts low or out-of-stock products. Counts come from the apps through the registry (§7). |
| **Menu search** | "Find a menu…" or <kbd>/</kbd> filters all menus; <kbd>Enter</kbd> opens the first match, <kbd>Esc</kbd> clears. |
| **Icons-only mode** | The button left of the page title shrinks the sidebar; remembered per computer. |
| **Planned items** | All 10 modules and every menu of the owner's structure are shown from day one. Menus not built yet are greyed out with a **Soon** tag and are not links (owner's structure, 2026-11-15; this replaced decision D22, which hid them). They become links automatically once their page exists. |

## 6. Dashboard and module pages

1. **Dashboard (`/`) is a module launcher only** — a search box ("Find a module", <kbd>/</kbd> to focus) and one tile per module the user may open, in the owner's order (Administration, Inventory, Master, Accounting, Procurement, Sales, Distribution, Transportation, Reports, IT Support). Modules with no page built yet carry a **Coming soon** tag. No KPIs or tables on the home page.
   The top bar shows the **company** (Provita Feed Limited) and the **project** (Provita Feed & Chicks).
2. Clicking a tile opens the **module overview** (`/modules/<key>/`): breadcrumb, module banner, the module's KPIs and work lists (moved here from the old dashboard), then the module's menus as cards.
3. A module that is unknown, not permitted or not yet built returns **404/403** from the server, not just a hidden tile.

## 7. Confirmation dialog

Any form with `data-confirm="…"` shows the standard Bootstrap modal (`#confirmModal`) instead of the browser's `confirm()` box. Use it for final or destructive actions (deactivate, cancel, close, delete draft). Without JavaScript the form still submits and the server still validates.

## 8. How to add a module, menu or overview block

All tiles, module pages and sidebar links come from **one list** in `apps/core/modules.py`:

```python
Module(
    key="masters",
    name="Masters",
    description="Products, categories and suppliers",
    icon="bi-collection",
    accent="teal",
    permission="product.view",
    section="Operations",
    menus=(
        Menu(
            "Products",
            "Item list with prices and reorder levels",
            "bi-box-seam",
            "product.view",
            "catalog:product_list",
        ),
    ),
)
```

- `permission` must be an action from `apps/accounts/permissions.py`.
- Leave `url_name` out while the page is not built — the menu stays hidden until it exists.
- KPIs, work lists and badge counts are **registered by the app that owns the data** in its `overview.py`, so `core` never imports business apps:

```python
from apps.core.registry import badge_provider, overview_section


@overview_section("inventory", order=10)
def stock_summary(request):
    if not can(request.user, "stock.view"):
        return None
    return {"title": "Stock", "template": "overview/inventory.html", "context": {...}}
```

  Register the module in the app's `AppConfig.ready()` (`from . import overview`).

## 9. Page template checklist

```django
{% extends "base.html" %}{% load erp_tags %}
{% block title %}Products{% endblock %}
{% block page_title %}Products{% endblock %}
{% block page_icon %}bi-box-seam{% endblock %}
{% block content %} … {% endblock %}
```

- Lists follow the table standard (§4); details use a `card module-banner accent-X` header.
- Forms use `includes/form_fields.html` (labels, invalid state, help text) and `BootstrapFormMixin` from `apps/core/forms.py`.
- No inline styles; add a small helper class to `app.css` instead.

## 10. Accessibility
- Every input has a `<label>`; icon-only buttons have `aria-label`.
- Status badges always contain text; colour is never the only signal.
- Visible focus rings (amber on forms, gold in the sidebar, violet on module tiles).
- Real links and buttons in the sidebar, `aria-expanded` on group toggles, `aria-current` on the active page.
