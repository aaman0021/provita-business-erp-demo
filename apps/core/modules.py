"""Registry of ERP modules: drives the dashboard launcher, the module pages and the sidebar.

The structure is the owner's (2026-11-15, docs/Project_Structure_Plan.md): one company, one project,
ten modules in a fixed order, each with its menus. One list keeps the launcher, the module pages and
the sidebar consistent.

* A module or menu is shown only to a user whose role passes its permission check
  (apps/accounts/permissions.py) — and every page checks again on the server.
* A menu without `url_name` is planned: it is shown greyed out as "Coming soon" (not a link), so the
  whole structure is visible from day one. This replaces decision D22, which hid planned menus.
"""

from dataclasses import dataclass

from django.urls import reverse

from apps.accounts.permissions import can

# Sidebar sections, in display order. The modules below follow the owner's order and fall into
# these sections without repeating one.
SECTIONS = ("People", "Operations", "Finance", "Commercial", "Insights", "Services")


@dataclass(frozen=True)
class Menu:
    label: str
    description: str
    icon: str
    permission: str
    url_name: str | None = None  # None = planned, shown as "Coming soon"
    # Related pages without a menu of their own: the sidebar highlights this menu on them too.
    covers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Module:
    key: str
    name: str
    description: str
    icon: str
    accent: str  # CSS accent name, see static/css/app.css (.accent-<name>)
    permission: str
    section: str
    menus: tuple[Menu, ...]

    @property
    def built_menus(self) -> tuple[Menu, ...]:
        return tuple(m for m in self.menus if m.url_name)


def _m(label, description, icon, permission, url_name=None, covers=()):
    return Menu(label, description, icon, permission, url_name, covers)


MODULES: tuple[Module, ...] = (
    Module(
        key="administration",
        name="Administration",
        description="Users, employees, roles, warehouses and approval policies",
        icon="bi-person-gear",
        accent="slate",
        permission="employee.view_directory",
        section="People",
        menus=(
            _m(
                "Users",
                "Login accounts: roles, passwords, locked accounts",
                "bi-person-badge",
                "user.view",
                "accounts:employee_list",
            ),
            _m(
                "HRM Employee Info",
                "Employee records, departments, designations",
                "bi-people",
                "employee.view",
                "accounts:hr_employee_list",
                ("accounts:department_list", "accounts:designation_list", "accounts:directory"),
            ),
            _m("Permissions", "What each role may do", "bi-shield-lock", "role.view", "accounts:permission_list"),
            _m("Roles", "Roles and the people who have them", "bi-person-vcard", "role.view", "accounts:role_list"),
            _m("Warehouse", "Stores and warehouses", "bi-building", "warehouse.view", "inventory:warehouse_list"),
            _m(
                "Approval Policies",
                "Who approves which documents",
                "bi-diagram-2",
                "approval_policy.manage",
                "masterdata:approval_policy_list",
            ),
            _m("Activity log", "Who did what, and when", "bi-journal-text", "audit.view_business", "reports:activity"),
        ),
    ),
    Module(
        key="inventory",
        name="Inventory",
        description="Stock on hand, ledger, adjustments, putaway, damage and transfers",
        icon="bi-boxes",
        accent="crimson",
        permission="requisition.view",
        section="Operations",
        menus=(
            _m(
                "Stock on hand",
                "Current balance of every item",
                "bi-stack",
                "stock.view",
                "inventory:stock_levels",
                ("inventory:stock_issue",),
            ),
            _m(
                "Stock Ledger inquiry",
                "Every stock movement, in order",
                "bi-journal-arrow-down",
                "stock.view",
                "inventory:stock_ledger",
            ),
            _m("Stock adjustment", "Correct counts up or down", "bi-sliders", "stock.adjust", "inventory:stock_adjust"),
            _m(
                "Stock putaway",
                "Move received goods into storage",
                "bi-box-arrow-in-right",
                "stock.view",
                "inventory:putaway_list",
            ),
            _m(
                "Stock damage",
                "Record damaged or expired stock",
                "bi-exclamation-octagon",
                "stock.view",
                "inventory:damage_list",
            ),
            _m(
                "Stock Transfer",
                "Move stock between warehouses",
                "bi-arrow-left-right",
                "stock.view",
                "inventory:transfer_list",
            ),
            _m(
                "Inventory report",
                "Low stock, movements and valuation",
                "bi-clipboard-data",
                "report.low_stock",
                "reports:inventory_reports",
            ),
            # Store requisitions (Phase 2) are not in the owner's list but stay usable: they open from
            # Stock on hand, and General Employees reach them from this module's page.
            _m(
                "Store requisitions",
                "Request materials from the store",
                "bi-clipboard-check",
                "requisition.view",
                "requisitions:sr_list",
            ),
        ),
    ),
    Module(
        key="masters",
        name="Master",
        description="Items, suppliers, sales people, banks and terms",
        icon="bi-collection",
        accent="teal",
        permission="product.view",
        section="Operations",
        menus=(
            _m(
                "Item group",
                "Top-level groups: feed, chicks, medicine…",
                "bi-diagram-3",
                "master.view",
                "catalog:item_group_list",
            ),
            _m(
                "Item category",
                "Categories and their items",
                "bi-tags",
                "product.view",
                "catalog:category_list",
                ("catalog:product_list",),
            ),
            _m(
                "Sales people",
                "Sales officers and territories",
                "bi-person-workspace",
                "sales_person.view",
                "masterdata:sales_person_list",
            ),
            _m("Supplier", "Supplier contacts and status", "bi-truck", "supplier.view", "suppliers:supplier_list"),
            _m("Banks", "Banks and branches", "bi-bank", "master.view", "masterdata:bank_list"),
            _m(
                "Terms & Conditions",
                "Reusable terms for orders and invoices",
                "bi-file-earmark-text",
                "master.view",
                "masterdata:terms_list",
            ),
        ),
    ),
    Module(
        key="accounting",
        name="Accounting",
        description="Chart of accounts, vouchers and journals",
        icon="bi-calculator",
        accent="emerald",
        permission="accounting.view",
        section="Finance",
        menus=(
            _m(
                "Bank account types",
                "Current, savings, …",
                "bi-credit-card-2-front",
                "accounting.view",
                "accounting:bank_account_type_list",
            ),
            _m(
                "GL voucher types",
                "Journal, payment, receipt, contra",
                "bi-card-list",
                "accounting.view",
                "accounting:voucher_type_list",
            ),
            _m("Journal List", "All posted journal entries", "bi-journal-text", "accounting.view", "reports:journal"),
            _m(
                "GL voucher", "Double-entry vouchers", "bi-receipt-cutoff", "accounting.view", "accounting:voucher_list"
            ),
            _m(
                "Charts Of Accounts",
                "Account groups and ledgers",
                "bi-diagram-3-fill",
                "accounting.view",
                "accounting:account_list",
            ),
        ),
    ),
    Module(
        key="procurement",
        name="Procurement",
        description="Requisitions, quotations, orders, receipts, invoices and payments",
        icon="bi-cart3",
        accent="amber",
        permission="purchase.view",
        section="Commercial",
        menus=(
            _m(
                "Purchase requisition",
                "Request to buy",
                "bi-clipboard-plus",
                "purchase.requisition",
                "purchasing:pr_list",
            ),
            _m(
                "Comparative Statement",
                "Compare supplier quotations",
                "bi-layout-three-columns",
                "purchase.view",
                "purchasing:cs_list",
            ),
            _m(
                "Purchase Order",
                "Create, approve and track orders",
                "bi-receipt",
                "purchase.view",
                "purchasing:po_list",
            ),
            _m(
                "Goods receive (GRN)",
                "Receive goods into stock",
                "bi-box-arrow-in-down",
                "purchase.receive",
                "purchasing:grn_list",
            ),
            _m(
                "Purchase Invoice",
                "Supplier bills against receipts",
                "bi-file-earmark-ruled",
                "purchase.invoice",
                "purchasing:pi_list",
            ),
            _m("Supplier payments", "Pay supplier invoices", "bi-cash-stack", "supplier.payment", "purchasing:sp_list"),
            _m("Procurement Report", "Purchases by supplier", "bi-graph-up", "report.purchases", "reports:purchases"),
        ),
    ),
    Module(
        key="sales",
        name="Sales",
        description="Price chart, DOC bookings, sales orders, delivery and invoices",
        icon="bi-bag-check",
        accent="pink",
        permission="sales.view",
        section="Commercial",
        menus=(
            _m("Customers", "Dealers, farmers and credit limits", "bi-people", "customer.view", "sales:customer_list"),
            _m("Sales price chart", "Prices per item and date", "bi-tags-fill", "sales.view", "sales:sales_price_list"),
            _m(
                "Doc Booking",
                "Advance bookings of day-old chicks",
                "bi-calendar-check",
                "sales.view",
                "sales:booking_list",
            ),
            _m(
                "Booking distribution",
                "Allocate chicks to bookings",
                "bi-diagram-2-fill",
                "sales.view",
                "sales:distribution",
            ),
            _m("Sales order - Feed", "Feed orders", "bi-basket", "sales.view", "sales:feed_orders"),
            _m("Sales order - DOC", "Day-old chick orders", "bi-egg", "sales.view", "sales:doc_orders"),
            _m(
                "Delivery Order", "Goods leaving the warehouse", "bi-truck-flatbed", "sales.view", "sales:delivery_list"
            ),
            _m("Sales Invoice", "Invoices and money receipts", "bi-receipt", "sales.invoice", "sales:invoice_list"),
            _m("Sales report", "Sales by item, customer and period", "bi-bar-chart", "report.sales", "reports:sales"),
        ),
    ),
    Module(
        key="distribution",
        name="Distribution",
        description="Delivery orders and distribution trips",
        icon="bi-signpost-split",
        accent="blue",
        permission="distribution.view",
        section="Commercial",
        menus=(
            _m("Delivery Order", "Orders ready for delivery", "bi-truck-flatbed", "sales.view", "sales:delivery_list"),
            _m(
                "Distribution Trips",
                "Deliveries grouped on a vehicle and route",
                "bi-geo-alt",
                "distribution.view",
                "distribution:trip_list",
            ),
            _m(
                "Distribution report",
                "Deliveries per trip, route and customer",
                "bi-bar-chart-line",
                "report.distribution",
                "reports:distribution",
            ),
        ),
    ),
    Module(
        key="transportation",
        name="Transportation",
        description="Vehicles, drivers, schedules, trip bills and expenses",
        icon="bi-truck",
        accent="cyan",
        permission="transport.view",
        section="Commercial",
        menus=(
            _m(
                "Transport registration",
                "Vehicles and their papers",
                "bi-card-checklist",
                "transport.view",
                "transport:vehicle_list",
            ),
            _m(
                "Vehicle type",
                "Truck, pickup, covered van…",
                "bi-truck-front",
                "transport.view",
                "transport:vehicle_type_list",
            ),
            _m("Transport employee", "Drivers and helpers", "bi-person-badge", "transport.view", "transport:crew_list"),
            _m(
                "Transport Schedule",
                "Vehicle availability and bookings",
                "bi-calendar-week",
                "transport.view",
                "transport:schedule_list",
            ),
            _m(
                "Vehicle Distribution",
                "Assign vehicles to trips",
                "bi-diagram-3",
                "transport.manage",
                "distribution:vehicle_board",
            ),
            _m("Trip bill", "Bills per trip", "bi-receipt-cutoff", "transport.expense", "distribution:bill_list"),
            _m(
                "Transport expense",
                "Fuel, tolls and repairs",
                "bi-fuel-pump",
                "transport.expense",
                "transport:expense_list",
            ),
            _m("Transport rent", "Rent for hired vehicles", "bi-cash-coin", "transport.expense", "transport:rent_list"),
            _m(
                "Transport report",
                "Costs and expiring papers",
                "bi-bar-chart-steps",
                "transport.view",
                "reports:transport_reports",
            ),
        ),
    ),
    Module(
        key="reports",
        name="Reports",
        description="Inventory, master, account, procurement, sales, distribution and transport reports",
        icon="bi-bar-chart-line",
        accent="violet",
        permission="report.low_stock",
        section="Insights",
        menus=(
            _m(
                "Inventory report",
                "Low stock, movements and valuation",
                "bi-clipboard-data",
                "report.low_stock",
                "reports:inventory_reports",
            ),
            _m(
                "Master report",
                "Items, suppliers and banks",
                "bi-collection",
                "master.view",
                "reports:master_reports",
            ),
            _m(
                "Account report",
                "Ledger, trial balance, profit & loss",
                "bi-calculator",
                "accounting.view",
                "reports:account_reports",
            ),
            _m("Procurement report", "Purchases by supplier", "bi-graph-up", "report.purchases", "reports:purchases"),
            _m("Sales report", "Sales by item, customer and period", "bi-bar-chart", "report.sales", "reports:sales"),
            _m(
                "Distribution report",
                "Deliveries per trip and route",
                "bi-bar-chart-line",
                "report.distribution",
                "reports:distribution",
            ),
            _m(
                "Transport report",
                "Transport costs and papers",
                "bi-bar-chart-steps",
                "transport.view",
                "reports:transport_reports",
            ),
        ),
    ),
    Module(
        key="support",
        name="IT Support",
        description="Raise and follow IT support tickets",
        icon="bi-headset",
        accent="navy",
        permission="support.view",
        section="Services",
        menus=(
            _m(
                "My tickets", "Raise a ticket and follow it", "bi-ticket-detailed", "support.view", "support:my_tickets"
            ),
            _m("Ticket desk", "All tickets: assign and resolve", "bi-inboxes", "support.manage", "support:ticket_desk"),
        ),
    ),
)

MODULES_BY_KEY = {m.key: m for m in MODULES}


def _menu_dict(menu: Menu) -> dict:
    return {
        "label": menu.label,
        "description": menu.description,
        "icon": menu.icon,
        "url": reverse(menu.url_name) if menu.url_name else None,
        "url_name": menu.url_name,
        "soon": menu.url_name is None,
        "cover_urls": [reverse(name) for name in menu.covers],
    }


def menus_for(user, module: Module) -> list[dict]:
    """Built menus of `module` the user may open, with resolved URLs."""
    return [_menu_dict(m) for m in module.built_menus if can(user, m.permission)]


def all_menus_for(user, module: Module) -> list[dict]:
    """Every menu the user's role may see, in order: built ones link, planned ones have soon=True."""
    return [_menu_dict(m) for m in module.menus if can(user, m.permission)]


def module_visible(user, module: Module) -> bool:
    """A module is shown when the user may view it and it has at least one menu for them (built or not)."""
    return can(user, module.permission) and bool(all_menus_for(user, module))


def modules_for(user) -> list[dict]:
    """Modules for the dashboard launcher, in the owner's order."""
    return [
        {
            "key": m.key,
            "name": m.name,
            "description": m.description,
            "icon": m.icon,
            "accent": m.accent,
            "section": m.section,
            "url": reverse("core:module", args=[m.key]),
            "built": bool(menus_for(user, m)),
        }
        for m in MODULES
        if module_visible(user, m)
    ]
