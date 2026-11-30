# Enterprise Upgrade Plan — Provita Business ERP

**Status:** Approved 2026-11-14 (Option A, decisions D10–D22 as recommended). **Phase 1 — done** (2026-11-14, see [development log, step 8](10-development-log.md)); the warm theme was restored at the owner's request (D10 reverted). **Phase 2 — done** (2026-11-14, [development log, step 10](10-development-log.md)); one deviation: roles stay defined in code (see D13 below). **Phase 3 — done** (2026-11-15, [development log, step 11](10-development-log.md)). **From 2026-11-15 the module list and the remaining schedule follow the owner's 10-module structure: see [Project_Structure_Plan.md](Project_Structure_Plan.md).**
_The assessment below describes the system as it was when the plan was written, before Phase 1._
**Prepared:** 2026-11-14
**Scope of this document:** current-state assessment, target architecture for nine top-level modules, UI/UX design system, dashboard and table standards, database changes, permissions, phased roadmap, testing strategy, risks, and the decisions that need your approval.

---

## 0. Summary for decision-makers

| Question | Short answer |
|---|---|
| What already works? | Login by Employee ID, three roles, employee administration, Masters, Inventory (permanent stock ledger), Store requisitions, Procurement (PO → approval → GRN), activity log recording, organised sidebar. Baseline: see §1.1. |
| What must be redesigned? | Visual theme (warm amber → navy/neutral corporate), the dashboard (→ module launcher only), every table (→ one reusable table system), the role model (3 fixed roles cannot cover HR, Accounts, Transport, Distribution and IT Support users). |
| What is new? | Administration/HRM restructuring, Accounting (double-entry), Distribution, Transportation, IT Support, and the still-unfinished Reports + API. |
| What first? | Phase 1 design system + dashboard, then Phase 2 Administration/HRM and the role model, because every new module depends on employees, departments and roles. |
| Biggest risk | **Scope versus deadline.** The full proposal is roughly 4–5 weeks of careful, tested work; the defence window is about 2.5–3.5 weeks from today. A scope decision is required (§11, decision D12). |

---

## 1. Current-state assessment

### 1.1 Verified baseline (not assumed)

| Check | Result |
|---|---|
| Git branch | `main`, 6 commits (one per step). Only uncommitted item: `docs/report/` (the generated PDF report). |
| Automated tests | **872 passed, 0 failed** — full suite re-run on 2026-11-14 for this analysis (7 min 33 s, without coverage) |
| Last coverage measurement | 96 % of application code (run on 2026-11-11, 872 tests). Not re-measured in this analysis. |
| Database | PostgreSQL 17 in Docker, healthy; `check_stock_integrity` reports the ledger consistent for every product (run 2026-11-14). |
| Environment risk | The development PC has 8 GB RAM; Docker/WSL fails to start when free memory drops to ≈1 GB. Larger test runs and more containers make this worse (§10, R9). |

### 1.2 Existing modules and functionality

| Module (app) | What works today | Notes for the upgrade |
|---|---|---|
| Administration (`accounts`, `audit`) | Employee-ID login, lockout, idle timeout, 3 roles (`ADMIN`, `MANAGER`, `STAFF`), create/edit/deactivate employees, password reset, append-only activity log (recorded, **no viewer yet**) | The `User` table currently *is* the employee record (name, department and designation as free text). Must be split into HR records and login accounts (§5.1). |
| Dashboard & navigation (`core`) | Module tiles, KPI cards, needs-reordering list, recent movements, work-waiting cards; sidebar with groups, badges, search, icons-only mode | Dashboard must become a pure launcher (§4). KPIs move to module landing pages. |
| Masters (`catalog`, `suppliers`) | Categories, products, suppliers: search, filter, sort, pagination, deactivation rules | Add **Units** as a proper master (currently a fixed choice list). |
| Inventory (`inventory`) | Permanent stock ledger (RECEIPT / ISSUE / ADJUSTMENT_IN / ADJUSTMENT_OUT), row locks, DB CHECK rules, direct issue, adjustments, integrity command | The single source of truth for stock. Distribution must post through it (§5.4). |
| Store requisitions (`requisitions`) | Request → approve → issue (partial/full) → close/cancel; requester cannot issue own | Keep. Requesters will become any employee with an account (General Employee role). |
| Procurement (`purchasing`) | PO draft → submit → approve/reject → receive (GRN with delivery details) → close/cancel | Keep. GRNs become a source of accounting entries (§5.2). |
| Reports | **Not built** — menu shows "Soon" | Still planned: low stock, movements, valuation, purchases, CSV export. |
| REST API | **Not built** | Still planned: small DRF API + Postman collection (original tech-stack requirement). |

### 1.3 UI/UX assessment

| Area | Finding | Impact |
|---|---|---|
| Theme | Warm amber gradient background, gradient page titles, glass cards, orange gradient buttons. This was introduced at your request on 2026-11-11. | The new direction (navy/neutral, restrained accents) **replaces** that decision. All 47 templates inherit the theme through `base.html` + `app.css` (367 lines), so the change is centralised but visible everywhere. |
| Tables | 17 tables, all `card > table-responsive > table`, styled by one shared CSS block; sortable headers and pagination are already shared partials. **No** toolbar component, row-action menu, record-count/page-size component, or unified status-badge system (three separate badge partials: document status, stock status, active/inactive). 13 templates still use inline `style=""`. | A real reusable table system is needed (§3). Good news: the markup is already uniform, so migration is mechanical. |
| Forms | Consistent field partial with errors and help text; sections in cards; confirmation via browser `confirm()` and one Bootstrap modal pattern for reasons. | Replace `confirm()` with one standard confirmation modal; standard form sections and button hierarchy. |
| Dashboard | Mixes navigation with operational data (5 KPI groups, 2 lists). | Becomes launcher only (§4). |
| Navigation | Sidebar is already permission-aware with groups, active page, badges and search. | Keep the behaviour; restyle; add section headings so 9 modules stay readable. |

### 1.4 Permission architecture assessment

- **Strengths:** one code-defined permission catalogue (43 actions), `can()` / `ensure_can()` / `@require_permission`, object rules (ownership, separation of duties), services re-check, POST-only changes, a data-driven test covering every URL × user type, default-deny for unknown actions.
- **Limitation:** roles are a fixed enum of three. New modules need at least HR, Accounts, Distribution, Transport and IT-support users, plus "ordinary employees" who only raise requisitions and IT tickets. Adding more enum values works technically but hard-codes every combination and gives Administrators no way to manage access, which the requested *Roles & Permissions* page implies.

### 1.5 Architecture observations

- `core` (dashboard + sidebar badges) currently imports `catalog`, `inventory`, `purchasing` and `requisitions`, while those apps import `core` helpers. This is a **circular app dependency** in design terms (it works because imports happen at function level, but it will get worse with five more modules). The launcher-only dashboard removes most of it; sidebar badges should move to a small registry that each app fills in (§6.3).
- `purchasing/services.py` and `requisitions/services.py` repeat the same state-machine pattern (transition table, lock, check, log). Distribution, Accounting vouchers and IT tickets need the same pattern → extract a shared, tested `core/workflow.py` for **new** modules; migrate the two existing ones only if time allows.
- The test suite takes about 12 minutes (27 with coverage). Adding five modules at the same test depth would roughly double that.

---

## 2. Target module architecture

### 2.1 Top-level modules (sidebar sections)

| Sidebar section | Modules | Accent (restrained) |
|---|---|---|
| People | **Administration** | Slate |
| Operations | **Masters**, **Inventory**, **Procurement**, **Distribution**, **Transportation** | Teal, Indigo, Amber, Blue, Cyan |
| Finance | **Accounting** | Emerald |
| Services | **IT Support** | Violet |
| Insights | **Reports** | Slate-blue |

### 2.2 Submodules

| Module | Submodules (menus) |
|---|---|
| Administration | HRM Information (company, departments, designations, org structure) · Employee Information · Employee Directory · User Accounts · Roles & Permissions · Activity Log |
| Masters | Product Categories · Products · Units · Suppliers · Customers/Distributors* |
| Inventory | Stock on Hand · Stock Ledger · Store Requisitions · Requisition Approvals · Issue against Requisition · Direct Stock Issue · Stock Adjustments |
| Procurement | Purchase Orders · Approvals · Goods Receipts |
| Accounting | Chart of Accounts · Account Groups · Journal Vouchers · Payment Vouchers · Receipt Vouchers · Income · Expenses · General Ledger · Trial Balance · Financial Reports |
| Distribution | Customers/Distributors* · Sales Orders · Order Approvals · Dispatch · Delivery Challans · Delivery Tracking · Returns |
| Transportation | Vehicles · Drivers · Routes · Trips · Fuel Records · Maintenance · Transport Expenses |
| IT Support | Support Overview · My Tickets · All Tickets (IT) · Ticket Categories · SLA/Priority settings |
| Reports | Inventory · Procurement · Accounting · Distribution · Transportation · IT Support |

\* Customers are master data used by Distribution and Accounting. **Recommendation:** keep the Customer table in the Distribution app (its main owner) and show the menu under Distribution only, to avoid two menus for one table.

### 2.3 Application (Django app) layering — no circular dependencies

```
Level 0  core (UI shell, helpers, workflow engine, registries)   audit
Level 1  accounts (login, roles)      hrm (company, departments, designations, employees)
Level 2  catalog · suppliers · accounting (chart of accounts, vouchers, posting service)
Level 3  inventory
Level 4  purchasing · requisitions · transport
Level 5  distribution (uses inventory, accounting, optional transport)
Level 6  support (IT tickets; depends on accounts/hrm only)
Level 7  reports · api (read-only consumers of everything above)
```

Rules:
1. An app may import only from **lower** levels.
2. `accounting` never imports `purchasing`, `inventory` or `distribution`. Business apps call `accounting.posting.post_system_voucher(...)` and pass a generic *source reference* (`"purchasing.GoodsReceipt:12"`).
3. `core` stops importing business apps. The dashboard reads the module registry; sidebar badges come from providers registered by each app in `AppConfig.ready()`.
4. A test (`tests/test_architecture.py`) parses imports and fails if a lower-level app imports a higher-level one.

---

## 3. UI/UX design system

### 3.1 Principles
Mature corporate look; navy navigation; white content surfaces on a light neutral background; **colour communicates meaning** (status, module identity, alerts), never decoration; one way to do each thing.

### 3.2 Design tokens (CSS custom properties)

| Token group | Values (proposed) |
|---|---|
| Neutrals | background `#f4f6f9`, surface `#ffffff`, surface-muted `#f8fafc`, border `#e2e8f0`, border-strong `#cbd5e1`, text `#0f172a`, text-muted `#64748b` |
| Navigation | sidebar `#0f1b2d` (deep navy), sidebar-hover `#16263d`, sidebar-active `#1d3557`, sidebar-text `#cbd5e1` |
| Brand / primary | primary `#1d4ed8` (blue), primary-hover `#1e40af`, focus ring `rgba(29,78,216,.25)` |
| Semantic | success `#15803d`, warning `#b45309`, danger `#b91c1c`, info `#1d4ed8`, neutral `#475569` — each with a soft tint (e.g. `#dcfce7`) for badges |
| Module accents | one per module (§2.1), used only for the module icon chip, the active sidebar marker and a 2-px table/header accent line |
| Typography | Segoe UI / system stack; 13.5 px base for data-dense screens; page title 20 px/600; section 15 px/600; table header 11.5 px/600 uppercase with letter-spacing; tabular numerals for numbers |
| Shape | radius 6 px (inputs, buttons, badges), 10 px (cards, modals); shadow `0 1px 2px rgba(15,23,42,.06)` and `0 4px 12px rgba(15,23,42,.06)` for raised surfaces only |
| Spacing | 4-px scale; page padding 24 px; card padding 16–20 px |
| Motion | 150 ms colour/opacity transitions only; no decorative animation |

### 3.3 Components (one partial/tag each, reused everywhere)

| Component | Purpose |
|---|---|
| `page_header` | Title, optional breadcrumb, primary action on the right |
| `table_toolbar` | Search (left) · filter controls · secondary actions/export (right) · active-filter chips |
| `data_table` CSS system | Header, zebra, hover, alignment, sticky header, responsive behaviour (§3.4) |
| `sort_th` | Exists — restyle only |
| `row_actions` | Primary action as a link; other actions in a kebab (⋯) dropdown; destructive items last, in red, with confirmation |
| `status_badge` | **One** semantic badge tag replacing the three current partials; maps every status in every module to the palette in §3.5 |
| `pagination_bar` | "Showing 21–40 of 132" · page size (10/25/50/100) · page links |
| `empty_state` | Icon, one-line explanation, primary action if the user may create |
| `confirm_modal` | Replaces browser `confirm()`; supports a required reason field |
| `form_section` | Titled group of fields; consistent label/help/error layout; button bar (primary, secondary, cancel link) |
| `module_overview` | Module landing page: KPI strip + shortcuts + work-waiting lists (the KPIs removed from the main dashboard) |

### 3.4 Table design standard (applies to every list)

1. Header: light slate background `#eef2f7`, 11.5 px uppercase semibold, 2-px top accent in the module colour; sticky on scroll.
2. Rows: 44 px comfortable height (36 px "compact" option for long ledgers); 1-px row separators; zebra `#f8fafc` on even rows; hover `#eff6ff`.
3. Alignment: text left; **numbers, quantities and money right-aligned with tabular numerals**; dates in one format (`14 Nov 2026`) and not wrapped; codes (SKU, document numbers) in a monospace-style font.
4. Column widths: code/number columns fixed and narrow; description columns flexible; actions column fixed at the end.
5. Status always as `status_badge`; never colour a whole row except for *exceptions* (e.g. a very light red tint for overdue tickets) — documented per table.
6. Toolbar always above the table, pagination always below, in the same positions on every page.
7. Empty, loading (server-rendered pages have no spinner; only filters/search show a "no results — clear filters" state) and error states use `empty_state`.
8. Responsive: ≥ 992 px full table; 576–991 px less important columns hidden (`d-none d-md-table-cell` rules defined per table); < 576 px horizontal scroll with the first column sticky. The page itself must never scroll sideways.
9. Totals rows (vouchers, POs, trial balance) use a bold footer with a top border.
10. Accessibility: `<th scope="col">`, `aria-sort` on sorted columns, visible focus, status text always present (colour is never the only signal).

### 3.5 Status palette (one mapping for all modules)

| Meaning | Colour | Statuses |
|---|---|---|
| Done / good | Green | Active, Approved, Received, Issued, Posted, Delivered, Completed, Resolved, In stock |
| In progress / waiting | Amber | Submitted, Pending, Partially received/issued/dispatched, In transit, In progress, Low stock |
| Problem / negative | Red | Rejected, Failed, Overdue, Out of stock, Critical |
| Neutral / not active | Grey | Draft, Inactive, Cancelled, Closed, Reversed, On hold |
| Information | Blue | Assigned, Planned, Dispatched, Open |

---

## 4. Main dashboard specification (module launcher)

**Contains only:** page title "Business Modules", subtitle "Select a module to continue", a module search box, and the module tiles the user is allowed to open.

| Rule | Detail |
|---|---|
| Tiles | Equal size (≈ 220 × 120 px), grid of 4–5 per row on desktop, 2 on tablet, 1 on phone. Each tile: module icon in a soft tinted square (module accent), module name, one-line description. Whole tile is the link; keyboard-focusable. |
| Permissions | Only modules where the user has the module's *view* permission. Unbuilt modules are **hidden** (recommendation; see D22). |
| Search | Client-side filter on name and description; `/` shortcut; "No module matches" state. |
| Removed | All KPI cards, statistics, stock summaries, pending-approval cards, recent activity, lists. |
| Where they go | Each module landing page (`/modules/<key>/`) gets a `module_overview`: e.g. Inventory → items, low/out of stock, recent movements; Procurement → waiting for approval/receipt; Administration → headcount by department; Accounting → unposted vouchers, trial-balance status. |
| Sidebar badges | Kept: they are navigation cues, not dashboard widgets (see D11). |

Regression impact: two dashboard assertions in current tests (`Needs reordering`, `waiting for approval`) move to the module-overview tests; dashboard tests change to "only authorised tiles, no KPI markup".

---

## 5. Module designs

### 5.1 Administration / HRM (Phase 2)

**Problem today:** `accounts.User` holds both the login and the HR data (name, free-text department and designation). Employees without a login (e.g. drivers, labourers) cannot exist; departments are inconsistent text.

**Target model**

| Table | Key fields | Rules |
|---|---|---|
| `hrm.Company` | name, address, contacts (single row, fictional) | One active company (multi-company is future work) |
| `hrm.Department` | code, name, parent (optional, for org structure), head (Employee, optional), active | Unique code/name; no cycles in parent chain |
| `hrm.Designation` | code, title, grade (optional), active | Unique title |
| `hrm.Employee` | **employee_id** (unique), full name, department FK, designation FK, reports-to (Employee), phone, email, joining date, employment status (Active, On leave, Resigned, Terminated), photo (future) | The HR record of a person. Deactivated, never deleted |
| `accounts.User` | login fields + **one-to-one `employee`** (required for new users) + role | Login account *of* an employee. `User.employee_id` stays as the login key and must equal `employee.employee_id` (enforced in the service + a consistency test; changing Django's `USERNAME_FIELD` is riskier than this controlled duplication) |

- **Employee Directory:** read-only searchable list for all employees (name, department, designation, phone/email) — no salary or personal data.
- **Employee Information:** full HR record, HR Officers and Administrators only.
- **User Accounts:** create an account *for* an existing employee (pick employee → role → password); resetting, locking and deactivating stay as today.
- **Payroll, leave, recruitment:** future extensions, not in scope.

**Data migration (reversible):** create `Department`/`Designation` rows from distinct existing text values; create one `Employee` per existing user; link them. Verified by a migration test and a before/after count check.

### 5.2 Accounting (Phase 4) — double-entry

**Tables**

| Table | Key fields |
|---|---|
| `AccountGroup` | code, name, nature (Asset, Liability, Equity, Income, Expense), parent |
| `Account` | code, name, group, nature (inherited), is_postable (leaf), is_bank_or_cash, is_control (e.g. Accounts Payable), active |
| `FiscalPeriod` (optional, recommended) | year/month, status Open/Closed — no posting into closed periods |
| `Voucher` | number by type (`JV-`, `PV-`, `RV-`, `SV-` for system), type (Journal, Payment, Receipt, System), date, narration, status, source reference (for system vouchers), created_by, submitted_by, posted_by/at, reversal_of, reversed_by |
| `VoucherLine` | voucher, account, debit, credit, description, optional party (supplier/customer/employee), optional cost centre (department) |
| `PostingRule` | event key (`grn.posted`, `stock.issue.internal`, `dispatch.posted`, …) → debit account, credit account |

**Invariants (tested, and checked by a `check_ledger` command)**
1. Each line has exactly one of debit/credit > 0 (DB CHECK).
2. A voucher can be posted only if it has ≥ 2 lines and **total debit = total credit** (checked in the posting service under a row lock).
3. Posted vouchers and their lines are **immutable** (same mechanism as the stock ledger) — no edit, no delete.
4. Corrections only by **reversal**: a new voucher with debits and credits swapped, linked both ways; the original becomes *Reversed*.
5. Trial balance always balances; the sum of all posted debits equals all posted credits.

**Lifecycle:** Draft → Submitted → Posted (→ Reversed). Drafts can be edited/deleted by their creator; posting by an Accounts Manager who is not the creator (maker–checker, D15).

**Payment / Receipt vouchers** are guided forms over the same tables (Payment: credit Cash/Bank, debit expense or payable; Receipt: debit Cash/Bank, credit income or receivable). **Income** and **Expenses** pages are filtered views of posted lines on income/expense accounts — *not* separate tables.

**Reports:** General Ledger (account, period, running balance), Trial Balance, Income Statement, Balance Sheet.

**Integration with existing modules (system vouchers, posted automatically in the same transaction as the business event):**

| Event | Debit | Credit |
|---|---|---|
| GRN posted | Inventory | Accounts Payable – Suppliers (no invoices module yet; see future work) |
| Stock issued against requisition | Consumption expense (by department) | Inventory |
| Adjustment out (damaged/expired) | Inventory loss | Inventory |
| Adjustment in (count correction) | Inventory | Inventory gain |
| Dispatch posted (Distribution) | Cost of goods sold | Inventory |
| Delivery confirmed / sales invoice | Accounts Receivable – Customers | Sales |
| Sales return | Inventory / Sales returns | COGS / Accounts Receivable |

**Valuation issue to decide (D17):** stock is valued at the product's *current* standard cost (D5). If a cost price changes, the ledger and the stock valuation drift apart. Recommendation: add a nullable `unit_cost` to `StockMovement` (captured at posting time) and use it for system vouchers; existing rows get the current cost in a data migration.

**Opening balances:** one opening journal voucher created from the current stock value and fictional cash/bank balances.

### 5.3 Transportation (Phase 6)

| Table | Key fields / rules |
|---|---|
| `Vehicle` | registration no. (unique), type, capacity (kg), ownership (Own/Hired), fitness/tax-token/insurance expiry dates, status (Available, On trip, Maintenance, Retired) |
| `Driver` | employee (optional; own drivers are employees), name, licence no. + expiry, phone, status |
| `Route` | code, origin, destination, distance (km), standard time |
| `Trip` | trip no., vehicle, driver, route, planned date, start/end odometer, status Planned → In transit → Completed / Cancelled; linked delivery challans (from Distribution) |
| `FuelRecord` | vehicle, trip (optional), date, litres, amount, odometer (must not decrease per vehicle) |
| `MaintenanceRecord` | vehicle, date, type, workshop, amount, next due date/odometer |
| `TransportExpense` | trip or vehicle, category (toll, parking, loading, other), amount |

Rules: a vehicle or driver cannot be on two active trips; expired licence/registration/insurance blocks assignment; end odometer ≥ start; costs can optionally create payment vouchers (Accounting).

### 5.4 Distribution (Phase 5) — uses the existing stock ledger

| Table | Key fields / rules |
|---|---|
| `Customer` | code, name, type (Distributor/Dealer/Retailer), contacts, territory, credit limit (optional), active |
| `SalesOrder` + lines | SO no., customer, date, status Draft → Submitted → Approved/Rejected → Partially dispatched → Dispatched → Delivered / Closed / Cancelled; lines: product, qty, unit price (default selling price) |
| `DeliveryChallan` (dispatch) + lines | DC no., sales order, dispatch date, warehouse, vehicle/driver/trip (optional, from Transportation), lines qty ≤ outstanding; **each line posts an `ISSUE` movement (reason DISPATCH) through `inventory.services.apply_movement`** |
| Delivery confirmation | delivered date, received by, remarks → status Delivered |
| `SalesReturn` + lines | against a delivery challan; qty ≤ delivered − already returned; posts `ADJUSTMENT_IN` with a new reason **SALES_RETURN** (no change to the movement-type CHECK constraint) |

**No second stock balance:** Distribution never stores stock quantities; it only creates ledger movements. The existing integrity command keeps covering everything. Availability is checked (warning) at approval and enforced (hard, under row lock) at dispatch.

### 5.5 IT Support (Phase 7)

| Table | Key fields / rules |
|---|---|
| `TicketCategory` | name, default assignee group, active |
| `Ticket` | ticket no., requester (user), category, priority (Low/Medium/High/Critical → SLA hours), subject, description, status Open → Assigned → In progress → Resolved → Closed (+ On hold, Reopened), assigned_to (IT agent), due_at (from SLA) |
| `TicketComment` | ticket, author, body, **internal** flag (hidden from requester) |
| History | every status/assignment/priority change written to the activity log and shown as a ticket timeline |

Rules: requesters see only their own tickets and non-internal comments; IT agents see all; only agents assign/change priority; requester may close or reopen a resolved ticket within N days; overdue = past `due_at` and not resolved.

### 5.6 Reports and API (Phase 3 — finish planned work)

- One reusable report framework: filter form + `data_table` + CSV export (with formula-injection protection) + audit log entry.
- Phase 3 reports: low stock, stock movements, stock valuation, purchase summary, activity-log viewer. Later phases add their own reports into the same framework.
- API (DRF, token auth): products, suppliers, stock levels/movements, purchase orders (read + workflow actions). Same services and permissions as the web UI; Postman collection with tests.

---

## 6. Database changes and integration

### 6.1 Changes by phase

| Phase | New tables | Changes to existing tables | Migration risk |
|---|---|---|---|
| 1 UI | — | — | None |
| 2 Admin/HRM | Company, Department, Designation, Employee, Role, RolePermission | `User`: + `employee` (1-to-1), `role` text → FK to `Role`; drop free-text department/designation **after** data migration | **High** (authentication table). Mitigation: backup, reversible data migration, full test suite, manual login check for every role |
| 3 Reports/API | DRF token table | — | Low |
| 4 Accounting | AccountGroup, Account, FiscalPeriod, Voucher, VoucherLine, PostingRule | `StockMovement`: + nullable `unit_cost` (D17) | Medium (touches the stock ledger table; additive only) |
| 5 Distribution | Customer, SalesOrder(+lines), DeliveryChallan(+lines), SalesReturn(+lines) | New movement reason `SALES_RETURN` (choices only) | Low |
| 6 Transportation | Vehicle, Driver, Route, Trip, FuelRecord, MaintenanceRecord, TransportExpense | `DeliveryChallan.trip` FK (nullable) | Low |
| 7 IT Support | TicketCategory, Ticket, TicketComment | — | Low |

**Safeguards for every migration phase:** `pg_dump` backup of the development database before migrating (non-destructive), reversible migrations, `makemigrations --check` in the test run, integrity commands (`check_stock_integrity`, new `check_ledger`) after migrating, no destructive operations without explicit approval.

### 6.2 Shared entities (single owner each)

| Entity | Owner app | Used by |
|---|---|---|
| Employee, Department, Designation | hrm | accounts, requisitions (department), transport (drivers), support, accounting (cost centres) |
| Product, Unit, Category | catalog | inventory, purchasing, requisitions, distribution, reports |
| Supplier | suppliers | purchasing, accounting (payables) |
| Customer | distribution | accounting (receivables), reports |
| Stock balance | inventory (ledger) | everyone — read-only; changes only via inventory services |
| Money movements | accounting (vouchers) | everyone — via the posting service only |

### 6.3 Removing the existing dependency cycle
- Dashboard becomes launcher-only → `core.views` no longer imports business apps.
- `core.navigation` badge counts move to a registry: each app registers `badge_providers` in `AppConfig.ready()`; `core` calls them without importing the apps.

---

## 7. Permissions and roles

### 7.1 Proposed model (D13)
- **Permission catalogue stays in code** (default deny; every action has a stable code such as `voucher.post`), so the permission-matrix test keeps working.
- **Roles become database records** (`Role`, `RolePermission`) seeded by a data migration that reproduces today's three roles *exactly*; behaviour is unchanged until an Administrator edits roles.
- **One role per user** (your original requirement), plus object rules (ownership, separation of duties) in code.
- The **Administrator** role is locked (cannot be edited or lose permissions); the last-admin protection stays.
- *Roles & Permissions* page: list roles, see the permission matrix per module, (Phase 2b) edit non-system roles.

### 7.2 Proposed role set

| Role | Main access |
|---|---|
| Administrator | Everything (system role, locked) |
| Manager | As today + approvals in Distribution; read Accounting reports |
| Inventory Staff | As today |
| HR Officer | Administration: employees, departments, designations, directory (no user accounts or roles) |
| Accounts Officer | Create/submit vouchers, view ledgers and reports |
| Accounts Manager | Post and reverse vouchers (not own), chart of accounts, periods, financial reports |
| Sales / Distribution Officer | Customers, sales orders, dispatch, returns (no approval) |
| Transport Officer | Vehicles, drivers, routes, trips, fuel, maintenance |
| IT Support Agent | All tickets, assignment, status, internal comments |
| General Employee | Directory, own requisitions, own IT tickets, own profile |

### 7.3 New permission actions (summary)

| Module | Actions |
|---|---|
| HRM | `employee.view_directory`, `employee.view`, `employee.manage`, `org.manage` (departments, designations, company), `role.view`, `role.manage` |
| Accounting | `account.view`, `account.manage`, `voucher.view`, `voucher.create`, `voucher.submit`, `voucher.post`, `voucher.reverse`, `period.close`, `finreport.view` |
| Distribution | `customer.view/manage`, `salesorder.view/create/edit_draft/submit/approve/cancel/close`, `dispatch.create`, `delivery.confirm`, `salesreturn.create` |
| Transportation | `vehicle.view/manage`, `driver.view/manage`, `route.manage`, `trip.view/create/manage`, `fuel.record`, `maintenance.record`, `transportexpense.record` |
| IT Support | `ticket.create`, `ticket.view_own`, `ticket.view_all`, `ticket.assign`, `ticket.update_status`, `ticket.comment_internal`, `ticketcategory.manage` |
| Reports | per-report `report.<name>` as today; financial reports require `finreport.view` |

Object rules: voucher maker–checker; sales-order approver ≠ creator; tickets visible to requester or IT; employee personal data only to HR/Admin.

---

## 8. Implementation phases (recommended order)

Your proposed order is sound. One change: **Accounting is *designed* in Phase 2 (alongside HRM) but *built* in Phase 4**, and the Phase 1 dashboard work also removes the dependency cycle so later phases start clean.

| Phase | Scope | Estimate (focused days incl. tests & docs) | Exit criteria |
|---|---|---|---|
| 1 ✅ | Design tokens, components, table system, status badges, confirm modal, launcher dashboard, module overview pages, sidebar sections; restyle all 47 templates | 2–2.5 | All existing tests green (dashboard tests updated, not deleted); every page checked in the browser at desktop and phone size |
| 2 ✅ | HRM tables + data migration, User↔Employee link, Role model seeded from today's roles, Directory, User Accounts, Roles & Permissions (view) | 2.5–3 | Every existing user can still log in with the same rights; permission matrix unchanged for existing roles |
| 3 ✅ | Reports framework + 4 reports + CSV + activity-log viewer; DRF API + Postman | 2–2.5 | Matrix covers new URLs; Postman run passes |
| 4 | Accounting core (COA, vouchers, posting, reversal, GL, TB, P&L, BS) + system vouchers for GRN, requisition issue and adjustments | 3–4 | `check_ledger` clean; TB balances; immutability and reversal tests |
| 5 | Distribution (customers, SO, dispatch/challan, delivery, returns) + stock + accounting integration | 3 | Stock integrity and ledger balance after every flow; concurrency test on dispatch |
| 6 | Transportation | 2 | Overlap/expiry rules tested |
| 7 | IT Support | 1.5–2 | Ticket visibility tests (requester vs agent vs internal comments) |
| 8 | Cross-module regression, Playwright journeys, QA documents (test plan, traceability, summary report), report/slides update | 3 | Exit criteria in docs/07 |
| **Total** | | **≈ 19–22 focused days** | |

### 8.1 Scope versus deadline (requires decision D12)
Today is 14 Nov; the 3–4-week window ends around 2–9 Dec (≈ 18–25 calendar days), and you also need review time and defence preparation. **The full plan does not fit safely.** Options:

| Option | Content | Risk |
|---|---|---|
| **A — Recommended** | Phases 1–4 complete; Phase 5 Distribution core (customers, SO, dispatch, delivery; returns later); Phase 7 IT Support (small, independent); Transportation as a **designed-only** module (documented, menus hidden) or a minimal Vehicles/Drivers/Trips slice if time remains; Phase 8 always | Fits with margin; every built module fully tested |
| B — All modules, thinner | All nine modules with basic CRUD and fewer rules/tests | Lower quality per module; weak for a QA-focused defence |
| C — Original plan only | Phases 1–3 + QA, new modules documented as future work | Safest, but much smaller product |

---

## 9. Testing strategy

| Area | Tests |
|---|---|
| Baseline protection | Full suite before and after every phase; no test deleted — only moved/updated with a reason in the development log |
| UI system | Template tests for components (badge class per status, pagination text, empty state, `aria-sort`); Playwright smoke screenshots of every list page at desktop/phone size; manual browser review |
| HRM / roles | Data-migration test (users → employees, text → FK); every existing role keeps identical permissions (matrix unchanged); new roles in the matrix; login regression for each role |
| Accounting | Balanced-voucher rule (boundaries: 0.01 differences, single line, both sides on one line); immutability; reversal; period lock; GL running balance; TB balance; randomised posting sequences keep `Σdebit = Σcredit`; system vouchers created for GRN/issue/adjustment with correct accounts; concurrent posting of one voucher |
| Distribution | State table (all actions × all states); dispatch/return quantities; stock integrity after every flow; concurrency on the last units; system vouchers |
| Transportation | Double-booking of vehicle/driver; expiry rules; odometer rules; cost totals |
| IT Support | Visibility (own vs all, internal comments); assignment permissions; SLA/overdue calculation; status transitions |
| Architecture | Import-layer test (no upward/circular imports) |
| Performance | Query-count limits on every new list page; keep sidebar ≤ 3 queries |
| Run time | Split fast suite (`-m "not slow"`, < 5 min) from full suite; optional `pytest-xdist` for parallel runs (D19) |

---

## 10. Risks and mitigations

| ID | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R1 | Scope exceeds the deadline | High / High | Decision D12; phase exit criteria; cut line agreed in advance |
| R2 | Visual redesign breaks layouts or hides actions | Medium / Medium | Central CSS + components; browser check of every page; Playwright screenshots before/after |
| R3 | Role/HR migration locks users out or changes access | Medium / High | Backup; reversible migration; matrix test proves identical permissions; per-role login check |
| R4 | Accounting errors (unbalanced or editable postings) | Medium / High | DB CHECK + service lock + immutability + `check_ledger` + randomised tests |
| R5 | Auto-posting makes business transactions fail (missing account mapping) | Medium / Medium | Posting rules seeded and validated at start-up; clear error message; test that every event has a rule |
| R6 | Stock and ledger valuation drift | Medium / Medium | Movement `unit_cost` (D17); reconciliation report (stock value vs Inventory account) |
| R7 | New circular dependencies | Medium / Medium | Layering rules + architecture test |
| R8 | Test suite too slow to run often | High / Medium | Fast/full split; optional parallel runs |
| R9 | 8 GB RAM: Docker fails under load | High / Medium | Close heavy apps; keep one database container; avoid running coverage and the browser at the same time |
| R10 | Real company data leaks into demo data | Low / High | Fictional seed data only; review before each commit |
| R11 | Duplicate workflow code grows with each module | Medium / Low | Shared `core/workflow.py` for new modules |

---

## 11. Decisions that need your approval

| ID | Decision | Recommendation |
|---|---|---|
| D10 | Replace the warm amber "colourful" theme (your 2026-11-11 request) with the navy/neutral corporate design system | ~~Yes~~ **Reverted by the owner on 2026-11-14:** the warm theme stays; the Phase 1 components (§3.3–§3.5) are drawn in it |
| D11 | Dashboard becomes launcher-only; KPIs move to module overview pages; sidebar badges stay | Yes |
| D12 | Scope for the defence | Option A (§8.1) |
| D13 | Roles become database records seeded from today's roles; permission catalogue stays in code; one role per user | Yes — **partly deferred in Phase 2:** new roles (HR Officer, General Employee) were added, but roles stay in code until roles must be edited in the UI. Seeded permission rows would be wiped by the transactional tests (concurrency and migration tests), and the read-only *Roles & permissions* page already shows the full matrix |
| D14 | Split HR data into an `Employee` table linked one-to-one to the login account, with a reversible data migration | Yes |
| D15 | Accounting maker–checker: may Administrators post their own vouchers? (Today Administrators are exempt from self-approval rules.) | **No exemption for posting financial vouchers** — standard accounting control |
| D16 | Business events post system vouchers automatically, in the same transaction | Yes (from Phase 4) |
| D17 | Add `unit_cost` to stock movements for accurate valuation | Yes |
| D18 | Sales returns use `ADJUSTMENT_IN` + new reason `SALES_RETURN` (no change to the ledger's sign constraint) | Yes |
| D19 | Allow `pytest-xdist` as a development-only dependency to keep test runs short | Yes |
| D20 | `pg_dump` backup before every migration phase (non-destructive) | Yes |
| D21 | Every employee who raises requisitions or IT tickets needs a login (General Employee role) | Yes |
| D22 | Hide modules that are not built yet (instead of showing "Soon") | Yes for the dashboard; keep a "Planned modules" note in the docs |

After approval, work starts with **Phase 1 only**, followed by a completion report and your review before Phase 2.
