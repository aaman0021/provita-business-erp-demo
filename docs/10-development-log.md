# 10 — Development Log

A step-by-step record of what was built, why, and how it was checked. The newest step is at the bottom.

---

## Step 0 — Planning (2026-11-10)
**Built:** planning documents 01–08 (architecture, database schema, permission matrix, workflows and business rules, requirements, security risks, QA strategy, roadmap).
**Decisions:** Django modular monolith with server-rendered pages; PostgreSQL; a service layer for all business rules; one central permission module; append-only activity log.

## Step 1 — Foundations, employee login, employee management (2026-11-11)
**Owner requests:** the project is for the Provita Group ERP; every employee has one role and logs in with their **Employee ID**; only the Administrator creates Employee IDs; the time available is 3–4 weeks.

**Built**
| Area | Details |
|---|---|
| Environment | Python 3.13 (installed with `uv`), Django 5.2 LTS, PostgreSQL 17 in Docker (`docker-compose.yml`), settings split into base/dev/test/demo, secrets in `.env` (not committed) |
| Employee model | `accounts.User` with `employee_id` (login ID, upper-case, unique), `full_name`, `role`, `department`, `designation`, `email`, lockout fields |
| Login | Employee ID + password; case-insensitive ID; lockout after 5 failures for 15 minutes; the same generic error for every failure; POST-only logout; 30-minute idle timeout |
| Permissions | `apps/accounts/permissions.py` — the whole permission matrix from doc 03 in one dictionary, plus `can()`, `ensure_can()` and `@require_permission` |
| Employee management | List with search/filters/pagination, create (next ID suggested, e.g. `PG-1234`), edit, change role, deactivate/reactivate, reset password; an admin cannot demote or deactivate themselves; the last active admin cannot be removed |
| Activity log | `audit.ActivityLog`, append-only (cannot be changed or deleted, even in bulk); passwords are never written to it |

**Tests:** 170 automated tests (models, permissions, login and lockout, employee management, activity log, and a permission-matrix test that fails if any URL has no access-control test). Coverage 95 %.
**Manual check:** login page, dashboard, employee list, employee detail and form validation checked in the browser.

## Step 2 — Colourful redesign, module dashboard, simpler passwords (2026-11-11)
**Owner requests**
1. The first design was too plain; make it colourful.
2. The dashboard should show the **basic modules** only.
3. Do not use strict password rules for now; use one simple default password.
4. Document everything and upload the project to GitHub.

**Built**
| Area | Details |
|---|---|
| Design | New theme (doc 09): amber gradient background, dark navy sidebar, gradient page titles, glass cards, orange buttons, company/role chips; Bootstrap Icons added (stored locally) |
| Login page | Glass login card with logo and an ERP illustration (both original SVGs in `static/img/`) |
| Dashboard | Module tiles for Administration, Masters, Inventory, Procurement and Reports, filtered by role, plus KPI cards |
| Module pages | `/modules/<key>/` lists each module's menus; menus not built yet show "Coming soon" |
| Module registry | `apps/core/modules.py` — one list drives tiles, module pages and the sidebar |
| Passwords | Only rule left: minimum 8 characters (`PASSWORD_MIN_LENGTH`). Leaving the password boxes empty gives the default password (`DEFAULT_EMPLOYEE_PASSWORD`). Forced password change at first login is switched off (`FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN=False`). The admin account and the local database user now use the simple password. |

**Important — what did *not* change:** Django still stores passwords as one-way **hashes**, never as plain text, and the login lockout still works. Only the strength rules were relaxed. This is acceptable for local development and the defence demo, but it is recorded as an accepted risk (doc 06, SEC-05). Before any real use: set `PASSWORD_MIN_LENGTH` to at least 10, restore the common-password and numeric-only checks, and turn the forced first-login change back on.

**Tests:** 210 automated tests pass. Added: module visibility by role, module pages, default password, 8-digit password accepted, one-box-only password rejected, module URLs in the permission matrix.
**Manual check:** login page, dashboard, Administration module page and employee list checked at desktop size (1366×768) and phone size (375×812); no browser console errors.

---

## Step 3 — Masters module: categories, products, suppliers (2026-11-11)
**Owner request:** "Build Masters next."

**Built**
| Area | Details |
|---|---|
| Apps | `apps/catalog` (Category, Product) and `apps/suppliers` (Supplier), each with models, services, forms, views, URLs and read-only Django-admin entries |
| Categories | List with product counts (active / total), search, status filter, sorting; create, edit, deactivate/reactivate. A category that still has active products cannot be deactivated (**BR-21**, new) |
| Products | List with search (SKU/name), filters (category, stock level, status), sortable columns, pagination; create, edit, deactivate/reactivate; detail page with stock figures and change history. SKU is stored in upper case and is unique ignoring case. Units: Pieces, Box, Bag, Pack, Kilogram, Ton, Litre, Metre (Bag and Ton added for a feed business). Prices shown in taka (৳) |
| Stock fields | `quantity_on_hand` exists with a database rule that it can never go below 0, but **no screen can edit it**: only the Inventory module will change it. Stock status (In stock / Low / Out) follows BR-17 |
| Suppliers | List with search, status filter, sorting; create (next code suggested, e.g. `SUP-007`), edit, deactivate/reactivate; detail page lists the products that use the supplier as their preferred supplier |
| Business rules | New or changed products must use an active category and an active supplier (checked in the form **and** in the service); a product can only be reactivated if its category is active; a selling price below cost price is allowed but shows a warning; cost price and stock value are hidden from Inventory Staff |
| Dashboard | New "Masters at a glance" cards: active products, low/out of stock, active categories, active suppliers (each card links to the filtered list) |
| Shared helpers | `apps/core/listing.py` (safe sorting with an allow-list), `apps/core/services.py` (change tracking, and deactivate/reactivate with an audit entry), template tags `sort_th` and `money` |
| Demo data | `python manage.py seed_demo` loads **fictional** data: 3 extra employees (one Manager, two Inventory Staff), 6 categories, 6 suppliers, 16 feed-industry products. It can safely be run again and refuses to run when DEBUG is off |

**Deferred on purpose:** BR-09 ("cannot deactivate a product or supplier that is on an open purchase order") is added in the Procurement step, when purchase orders exist.

**Bug found by the tests:** the sort helper accepted `?sort=--name` (two dashes). Fixed so that only one leading `-` is allowed; a regression test covers it.

**Tests:** 391 automated tests pass (181 new). Added: product, category and supplier models and database rules; price boundaries (EC-08); stock-status boundaries (BR-17); SKU and name uniqueness ignoring case; posting `quantity_on_hand` is ignored; inactive category/supplier rules; warning for selling below cost; cost hidden from staff; XSS escaping; special characters in search; sort allow-list; fixed query count on the product list; the demo-data command; every new URL added to the permission matrix.
**Manual check:** Masters module page, product list, product detail and supplier list checked in the browser at 1366×768; no console errors.

---

## Step 4 — Inventory module: stock ledger, issue, adjustments (2026-11-11)
**Owner request:** "Build Inventory next."

**Built**
| Area | Details |
|---|---|
| Stock ledger | New app `apps/inventory` with `StockMovement`: one row per stock change (type, signed quantity, balance after, reason, note, who, when). Rows can never be changed or deleted, not even in bulk; mistakes are fixed with an opposite adjustment (BR-07) |
| Database rules | quantity is never 0; issues/adjustments-out must be negative and receipts/adjustments-in positive; balance after is never negative; a product with movements cannot be deleted |
| Services | `issue_stock`, `adjust_stock` and the shared `apply_movement` (to be reused by goods receipts). Each runs in one transaction and **locks the product row** (`SELECT … FOR UPDATE`), so simultaneous users cannot push stock below zero (EC-01) |
| Rules | Quantities are whole numbers 1–1,000,000 (BR-05); stock can never go below 0 (BR-04); every movement needs a reason that fits its type, and "Other" needs a note (BR-06); inactive products cannot be issued or adjusted in, only adjusted out (BR-08) |
| Stock on hand page | Active products by default; filters (search, category, stock level, status), sortable columns, summary cards (active items, in stock, low, out, and stock value at cost for Managers/Admins), quick Issue / Adjust / Ledger buttons per row |
| Stock issue page | Only active products that have stock are listed; the quantity is checked against what is on hand before saving; recent issues shown beside the form |
| Stock adjustment page | Increase or decrease with matching reasons (opening balance, count correction, damaged, expired, other); recent adjustments shown beside the form |
| Stock ledger page | Every movement, newest first, with filters for product, type, reason and date range (start must not be after end, EC-24) |
| Product page | Recent stock movements with Issue / Adjust / Full ledger buttons |
| Dashboard | "Needs reordering" (5 most urgent products at or below their reorder level) and "Recent stock movements" (FR-DASH-03) |
| Integrity check | `python manage.py check_stock_integrity` compares every product's stock with its ledger (INV-1, INV-2, INV-5) and exits with code 1 if anything is out of balance |
| Demo data | `seed_demo` now records opening balances (through the ledger) and a few issues/adjustments, giving a mix of in-stock, low-stock and out-of-stock products |
| Access | All three roles can view stock, issue and adjust (doc 03 §3.5); stock value is shown only to Managers and Administrators |

**Tests:** 476 automated tests pass (85 new), overall coverage 97 %, services 100 %. New: issue and adjustment rules, quantity boundaries, reason/direction combinations, inactive-product rules, permanent ledger (cannot change or delete), database CHECK rules, a randomised 120-operation run that must keep every invariant, the integrity command (including tampering detection and exit code), **two concurrency tests with real parallel database transactions** (two users taking the last 5 units at once: exactly one succeeds; ten parallel issues: exactly six succeed and every balance follows the previous one), screen tests for all four pages, dashboard lists, query-count limits, and the new URLs in the permission matrix.
**Manual check:** stock on hand, stock issue (including refusing 40 bags when 35 are on hand) and ledger pages checked in the browser at 1366×768; no console errors. Fixed a layout issue where the stock-value card wrapped "৳" onto its own line.

---

## Step 5 — Procurement module: purchase orders, approvals, goods receipts (2026-11-11)
**Owner request:** build Procurement.

**Built**
| Area | Details |
|---|---|
| App | `apps/purchasing`: `PurchaseOrder`, `PurchaseOrderLine`, `GoodsReceipt` (GRN) and `GoodsReceiptLine`. Each receipt line is linked one-to-one to the `RECEIPT` stock movement it created |
| Numbers | `PO-2026-00001`, `GRN-2026-00001` (shared helper `apps/core/numbering.py`) |
| Workflow | Draft → Submitted → **Approved** or **Rejected** → Partially received → Received. A rejected PO can be reopened as a draft, corrected and submitted again. Cancel (only before anything is received) and short-close (after a partial receipt) need a reason. One transition table (`TRANSITIONS` in `services.py`) drives both the buttons on the page and the tests |
| Separation of duties | A Manager cannot approve or reject a PO they created (Administrators are exempt, D6). Staff can edit, submit and delete only their own drafts |
| Receiving | The receive form shows ordered / received / outstanding per line; the GRN records delivery challan no., vehicle no., driver name and phone, and remarks. All lines are posted in one transaction: if one line is wrong (e.g. more than outstanding), nothing is saved (EC-15). Over-delivery is refused (D8). Stock is added through the inventory service, so the ledger stays consistent |
| BR-09 | Products and suppliers on an open PO (submitted, approved, partially received) can no longer be deactivated |
| Pages | PO list with status tabs and filters, "waiting for approval" list, create/edit with an "Add line" button, PO detail with action buttons, reason pop-up and timeline, receive form, goods-receipt list ("waiting to be received" + posted receipts) and GRN detail |
| Dashboard & supplier page | Cards: POs waiting for approval, waiting to be received, my drafts/rejected. The supplier page lists its recent POs |
| Demo data | Six fictional POs, one in each main state |

**Bug found by the tests:** the demo-data command assumed the first Administrator has a fixed Employee ID; it now uses whoever the first Administrator is.

## Step 6 — Store requisitions: request → approve → issue (2026-11-11)
**Owner request:** "Add requisitions too."

**Built**
| Area | Details |
|---|---|
| App | `apps/requisitions`: `StoreRequisition`, `RequisitionLine`, `StoreIssue` and `StoreIssueLine` (each issue line linked one-to-one to its `ISSUE` stock movement). Numbers `SR-2026-00001`, `SI-2026-00001` |
| Workflow | Draft → Submitted → Approved / Rejected → Partially issued → Issued; reopen after rejection; cancel (nothing issued yet) or close (after a partial issue) with a reason |
| Who does what | Anyone can request. Managers/Administrators approve, but not their own requests (Administrators exempt). **The person who requested cannot issue their own requisition** (Administrators exempt) — the store hands out. Requesters may cancel their own requests; Managers can cancel any |
| Issuing | Shows requested / already issued / still to issue / in store. Suggested quantities are capped at what is in store. All lines are posted together; if the store does not have enough of any item, nothing is issued |
| Stock | Every issue becomes an `ISSUE` movement with reason "Internal use / production" and a note with the issue number, SR number and department |
| Pages | Requisition list (status tabs, "only mine" filter), approvals list, "waiting to be issued" list, create/edit with "Add item", detail with actions and timeline, issue form, store-issue list and detail |
| Menus | Inventory now has Store requisitions, Requisition approvals and Issue against requisition. The old direct issue is renamed **Direct stock issue** (for dispatches that do not need a request) |
| Dashboard | Cards: requisitions waiting for approval, waiting to be issued, my open requisitions |
| Demo data | Five fictional requisitions in different states |

**Environment note:** Docker Desktop stopped once during this step, which made the database unreachable. Restarting Docker Desktop fixed it; no data was lost (the database lives in a Docker volume).

**Tests (steps 5 and 6):** 849 automated tests pass (373 new across steps 5 and 6), overall coverage 96 %. New: two 72-case **state-transition tables** (every action from every state, for POs and for requisitions), create/approve/receive/issue rules, separation of duties, all-or-nothing posting, over-delivery and over-issue, BR-09, **parallel-transaction tests** (two managers approving the same PO at once, receive vs cancel, double-click on receive), screen tests, and every new URL in the permission matrix.
**Manual check:** PO list, PO detail, new PO form ("Add line"), goods-receipt list, Inventory module page, requisition list, requisition detail and issue form checked in the browser; no console errors.

---

## Step 7 — Organised sidebar (2026-11-11)
**Owner request:** make the sidebar and the page more organised.

**Built** (details in [doc 09 §2a](09-ui-design-guide.md))
- Sidebar groups per module with their menus listed underneath, the current module open and the current page highlighted.
- Also: coloured module icons, "needs action" badges with live counts, a menu search with the <kbd>/</kbd> shortcut, an icons-only mode remembered per computer, greyed "Soon" menus, and accessible markup.
- New `apps/core/navigation.py` (one function builds the tree for the logged-in user); the old flat module list was replaced.

**Tests:** 872 automated tests pass (23 new). New: the active menu for 12 different pages (longest-address rule), groups and menus by role, badge counts (approvals, low stock), "Soon" menus, a limit of 3 database queries for the whole sidebar, and the rendered sidebar (search box, toggle, `aria-current`).
**Manual check:** desktop (1366×768), icons-only mode (remembered after reload), menu search and keyboard shortcut, and phone view (375×812); no console errors.

---

## Step 8 — Enterprise Upgrade Phase 1: design system, launcher, module overviews (2026-11-14)
**Owner request:** the "Enterprise ERP — Major Product Upgrade" brief. Analysis first ([Enterprise_Upgrade_Plan.md](Enterprise_Upgrade_Plan.md)), then "Approve, start Phase 1" — Option A and decisions D10–D22 as recommended.

**Baseline before any change:** 872 tests passed (full run on 2026-11-14).

**Built** (details in [doc 09](09-ui-design-guide.md))
| Area | Details |
|---|---|
| Visual identity | Colourful amber/gradient theme replaced by a corporate one: navy sidebar, neutral `#f4f6f9` background, one primary blue, CSS design tokens in `:root`, one accent class per module (`accent-teal`, `accent-indigo`, …) |
| Table system | Every list now has the same toolbar → table card → footer. The footer shows "Showing x–y of N …", rows per page (10/25/50/100, server-side allow-list) and page links, and keeps search/filters. Row-action menus (⋯) on categories and stock on hand |
| Status badges | One `{% status_badge %}` tag and one tone map (success / warning / danger / info / neutral) for every status in every module, always with text |
| Confirmation dialog | `data-confirm` forms now open one standard Bootstrap dialog instead of the browser's `confirm()` box |
| Dashboard | Module launcher only: search ("Find a module", <kbd>/</kbd>) and one tile per permitted module. All KPIs moved to the module overview pages |
| Module overviews | `/modules/<key>/` shows breadcrumb, banner, the module's KPIs and work lists (low stock, recent movements, approvals waiting, …), then its menus |
| Sidebar | "All modules" link and section headings (People, Operations, Finance, Services, Insights). Menus/modules that are not built are hidden (D22) — Reports returns 404 until its first report exists |
| Login | Split layout: navy product panel and a plain "Sign in" card |
| Templates | All templates restyled; no inline styles left (except the stand-alone 500 page) |
| Architecture | Removed the dependency cycle between `core` and the business apps. A new registry (`apps/core/registry.py`) lets each app plug in its overview sections, sidebar badge counts and deactivation guards. BR-09 (no deactivating a product or supplier on an open PO) is now a guard registered by purchasing — same behaviour, same tests. Shared form and admin helpers moved to `core` |

**Automatic layering check:** `tests/test_architecture.py` reads every app file's imports and fails if a file imports from a higher layer (core kernel → audit → core services → accounts → core shell → masters → inventory → procurement/requisitions). It found 9 violations when first run; all were fixed in code, not by relaxing the rule.

**Bug found by the tests:** the new table footer printed the count and the word on separate lines (`28⏎ movements`); the existing ledger test, which checks for "1 movement", caught it. Fixed in `includes/pagination.html`.

**Tests:** 998 automated tests pass (126 more than the 872 baseline), overall coverage 96 % — full pytest run. *(Correction 2026-11-19: the repository never contained Playwright browser tests — not in the working tree nor in git history — so this run was the pytest suite only. The earlier wording was wrong. Browser tests were first added in step 19.)* No existing test was deleted; tests that checked the old dashboard KPIs now check the same figures on the module overview pages. New: architecture rules (one check per source file), status tones, page-size allow-list, footer text, confirm dialog, table system on every list, row actions, sidebar sections, registry hooks, hidden unbuilt modules, and the Reports 404 in the permission matrix.
**Manual check (built-in browser, local dev data):** 43 pages and forms load (status 200; Reports 404 as intended), none with old tables, old badges, inline styles or "Coming soon"; no horizontal page scroll on 32 pages at 375 px; launcher search, Esc and empty message; row menu and confirm dialog ("Go back" leaves the record unchanged); all page and static requests 200/304. `makemigrations --check`: no changes. ruff: clean.

---

## Step 9 — Previous theme restored (2026-11-14)
**Owner feedback on Phase 1:** "the previous theme was perfect. why did you change that?? keep the previous theme".

The navy/neutral look from Phase 1 (decision D10) was reverted. The warm theme is back exactly as before (amber background, floating navy sidebar, gradient tiles and titles, glass cards, original login page), and the new Phase 1 parts (table system, status badges, launcher, module overviews, confirm dialog) are now drawn in it. Inventory is crimson and Reports violet again. Committed separately before Phase 2; 998 tests passed.

**Lesson recorded:** a visual change bundled into a large plan approval is not a real opt-in; ask separately and show a sample first.

---

## Step 10 — Enterprise Upgrade Phase 2: Administration / HR records and new roles (2026-11-14)
**Owner request:** "keep the previous theme and start phase 2".

**Built** (details in [doc 02 §5b](02-database-schema.md), [doc 03 §3.10](03-roles-and-permissions.md), [doc 04 BR-23…26](04-business-workflows-and-rules.md), [user guide §4](11-user-guide.md))
| Area | Details |
|---|---|
| HR records | `Department` (code, name, parent), `Designation`, `Employee` (Employee ID, name, department, designation, line manager, contacts, joining date, employment status). Employees without a login are possible (drivers, labourers) |
| Login ⇔ HR record | Every login account is linked one-to-one to the HR record with the same Employee ID; name and email stay identical on both. Creating an account for a new ID creates a basic HR record automatically |
| Data migration | Existing free-text departments/designations became records and every account got an HR record; the text columns were then dropped. Reversible, tested forward and backward. Dev database backed up with `pg_dump` first (D20); all four existing users kept their department and designation |
| New roles | **HR Officer** (employee records, departments, designations, status) and **General Employee** (directory, own profile, own store requisitions). Default deny: neither gets Masters, stock, Procurement, accounts or roles |
| Rules | Leavers lose their login in the same transaction and cannot be reactivated (BR-23); departments/designations in use cannot be deactivated, no loops in departments or reporting lines (BR-24); account ⇔ record consistency (BR-25); requesters outside the store see only their own requisitions (BR-26) |
| Screens | Employee directory (everyone), Employees list/detail/form with employment status and "Create login", Departments, Designations, User accounts (renamed from "Employees"), Roles & permissions (read-only matrix from the code), People figures on the Administration overview |
| Demo data | Fictional departments and designations; an HR Officer, a General Employee and three employees without logins (one on leave) |

**Deviation from the plan (D13):** roles stay defined in code instead of database tables. Seeded permission rows would be wiped by the transactional tests (concurrency and migration tests), and nothing edits roles yet; the read-only page shows the exact enforced matrix. To revisit when role editing is needed.

**Bugs found by the tests**
- An over-long Employee ID raised a database error instead of a validation message (the HR record was created before the login was validated). Fixed: validate first.
- The "inactive department cannot be assigned" check trusted the department object it was given; a department deactivated a moment earlier could still be assigned through a stale object. Fixed: the checks read the database.
- The requisition list template used the `can` tag without loading it (crashed once the "Store issues" button became permission-dependent). Fixed.
- The full run warned that the department and designation lists had no fixed order when paginated (Django drops the default ordering on grouped queries), so pages could repeat or skip rows. Fixed with an explicit order.

**Tests:** 1365 automated tests pass (367 more than before Phase 2), overall coverage 94 % — full pytest run. *(Correction 2026-11-19: the repository never contained Playwright browser tests — not in the working tree nor in git history — so this run was the pytest suite only. The earlier wording was wrong. Browser tests were first added in step 19.)* New: the data migration forward and backward on PostgreSQL; 39 HR tests (record ⇔ account consistency, leavers, last-admin protection, department and reporting-line loops, deactivation rules, email uniqueness across records, permissions at service level, requisition privacy, roles page, prefilled "Create login"); every new URL in the permission matrix, and **both new roles on every existing URL** (default deny proven for the whole application). Existing tests that described the old Administration visibility were updated, not removed.
**Manual check (built-in browser, local demo data):** all Phase 2 pages load as Administrator; signed in as the HR Officer, HR pages open while user accounts, roles, Masters, stock and Procurement return 403 and only Administration and Inventory appear on the launcher. `check_stock_integrity`: consistent. `makemigrations --check`: no changes. ruff: clean.

---

## Step 11 — Enterprise Upgrade Phase 3: reports, activity log viewer, REST API (2026-11-15)
**Owner request:** "Start Phase 3".

**Built**
| Area | Details |
|---|---|
| Report framework | `apps/reports/`: a report = filter form + columns + rows + totals. One page template shows any report (toolbar, summary cards for **all** matching rows, table, rows per page); one CSV export serves them all. Missing filters keep their defaults (e.g. last 30 days); date ranges are limited to one year |
| Reports | **Low stock** (needed quantity), **Stock movements** (units in / out / net), **Stock valuation** (cost × quantity, largest category), **Purchase summary** (per supplier: ordered, received, outstanding on open orders) |
| Activity log viewer | A report under Administration. Managers see business events; logins, password resets, role changes, user accounts and HR records are shown to Administrators only |
| CSV export | Whole result (up to 50,000 rows), UTF-8 with BOM for Excel, formula-like text defused with `'` (SEC-12) while numbers stay numbers, every export written to the activity log with its filters and row count |
| REST API v1 | `apps/api/` (Django REST Framework): token login through the web login form (same lockout and generic error), `me`, products, suppliers, stock ledger, stock issue/adjust, purchase orders with create/submit/approve/reject/cancel/close/receive. Every endpoint names its permission code; the services check ownership and self-approval again. Money fields hidden from roles without `finance.view`. Tokens are deleted when an account is deactivated or its password changes (SEC-18) |
| Postman | `docs/postman/`: 25 requests, 48 tests (three roles, hidden money fields, stock rules, full PO workflow, 401/403/405 checks); environment without passwords. Guide: [doc 12](12-api-guide.md) |
| Menus | Reports module now built (Low stock, Stock movements, Stock valuation, Purchase summary); Activity log under Administration |
| Database | Only DRF's standard token table (`authtoken`, 4 migrations). Dev database backed up with `pg_dump` first (D20) |

**Bugs found while building/testing**
- `Report` was first written as a dataclass, whose constructor would have overwritten every report's settings with empty defaults. Changed to a plain class before any report used it.
- Filling in only one filter (e.g. a product) dropped the default date range, so the movement report showed nothing. Fixed: missing filters keep their defaults.
- The API permission class answered 403 to `PUT`/`DELETE` on the read-only stock ledger; 405 is the correct answer. Fixed (still refused either way).
- Doc 06 promised (SEC-18) that tokens are deleted on deactivation/password reset and that shared Postman files hold no passwords; neither was true in the first draft. Both implemented and tested.

**Tests:** 1622 automated tests pass (257 more than after Phase 2), overall coverage 94 % — full pytest run. *(Correction 2026-11-19: the repository never contained Playwright browser tests — not in the working tree nor in git history — so this run was the pytest suite only. The earlier wording was wrong. Browser tests were first added in step 19.)* New: 30 report tests (figures, filters, date limits, access per role, the manager/admin split of the activity log, CSV content, formula defusing, export logging, all rows exported, invalid filters not exported), 26 API tests (tokens, lockout, inactive users, token revocation, permissions per role, hidden money fields, stock rules, PO workflow, over-delivery, duplicate/foreign lines, self-approval), and 186 new permission-matrix cases (every report and API URL × anonymous + five roles). The D22 "hide unbuilt modules" tests now use made-up planned modules, so they keep working as real modules get built.
**Live check:** a script that replays the Postman flow against the running server passed 29 of 29 checks. All five reports were opened in the built-in browser on the demo data (status 200, correct totals, error shown for a reversed date range, CSV download). The Postman collection itself was **not** run: Node.js/Newman is not installed on this PC.

---

## Step 12 — Owner's 10-module structure, company and project (2026-11-15)
**Owner request:** one company (**Provita Feed Limited**), one project (**Provita Feed & Chicks**), ten modules on the dashboard with a given list of menus, three weeks maximum; table headings in colour.

**Done in this step** (plan: [Project_Structure_Plan.md](Project_Structure_Plan.md))
| Area | Details |
|---|---|
| Company / project | Settings `COMPANY_NAME`, `PROJECT_NAME`; company and project chips in the top bar; both on the login card |
| 10 modules | Administration, Inventory, Master, Accounting, Procurement, Sales, Distribution, Transportation, Reports, IT Support — in the owner's order and with the owner's menu names |
| Existing pages mapped | Users, HRM Employee Info, Permissions, Roles (split into two pages), Stock on hand, Stock Ledger inquiry, Stock adjustment, Item category, Supplier, Purchase Order, Goods receive (GRN), Inventory / Procurement reports |
| Planned menus | Shown greyed out with **Soon** in the sidebar and **Coming soon** on module pages and tiles; not links (replaces D22). Each planned module/menu already has a permission code, so only the right roles see it |
| Nothing lost | Pages outside the new list stay reachable: Items (from Item category), Store requisitions and Direct issue (from Stock on hand; Store requisitions also stays in the Inventory menu for General Employees), Departments, Designations (from HRM Employee Info), Employee directory (menu under your name), Activity log (Administration) |
| Sidebar | A menu also lights up on its related pages (e.g. Item category on the item pages); approval badges moved to *Purchase Order* and *Store requisitions* |
| Tables | Column headings in the module colour with white text |

**Tests:** 1684 automated tests pass (full pytest run). *(Correction 2026-11-19: the repository never contained Playwright browser tests — not in the working tree nor in git history — so this run was the pytest suite only. The earlier wording was wrong. Browser tests were first added in step 19.)* The module tests now check the ten modules, their order and every menu name against the owner's list, the "Coming soon" behaviour, and role visibility; the permission matrix covers the new module pages and the Permissions page.

---

## Step 13 — Week 1: masters, warehouses, stock per warehouse, transfers, putaway, damage (2026-11-17)
**Owner request:** "Yes, start week 1" (with the recommended answers: items inside Item category, Customers under Sales, existing stock into a Main Warehouse, keep Activity log and Store requisitions).

**Built**
| Area | Details |
|---|---|
| Simple-master framework | `apps/core/crud.py`: one definition = list (search, status filter, colour table, ⋯ menu), create/edit form, activate/deactivate with guards, activity log, server-side permission checks. Codes accepted in any letter case |
| Master | **Item group** (categories now belong to a group), **Banks**, **Terms & Conditions**, **Sales people** (new app `masterdata`) |
| Administration | **Warehouse** (storage / receiving area, one default) and **Approval Policies** (who approves damage and transfers, from which value; built-in defaults) |
| Stock per warehouse | `StockBalance` per warehouse and item; every movement records its warehouse and the balance there. The stock engine locks item and balance, never lets a warehouse go below zero, and defaults to the default warehouse, so purchasing and requisitions kept working unchanged. Integrity check now also checks every warehouse |
| Inventory | **Stock Transfer** (TRF-…), **Stock putaway** (PUT-…, receiving area → storage, prefilled from what is waiting), **Stock damage** (DMG-…, approval by policy), warehouse filter on Stock on hand and the ledger, stock by warehouse on the item page; GRN receives into a chosen warehouse (receiving area by default) |
| Reports | **Master report**: item list, supplier list, bank list |
| API | Movements show their warehouse; issue/adjust accept an optional warehouse |
| Data migration | Existing stock moved into **WH-MAIN Main Warehouse** (reversible; tested forward and backward). Dev database backed up with `pg_dump` first; integrity check clean afterwards. Demo data: a receiving area, Feed Mill Store, Hatchery Store, item groups, banks, terms, sales people, one posted transfer and one damage report waiting for approval |

**Bugs found while testing**
- A code typed in lower case (e.g. `dbbl-mtj`) was refused, because the capitals-only check ran before the save that converts to capitals. Fixed for every master: codes are converted before validation.
- The issue, adjustment and goods-receipt forms first made the warehouse compulsory, which broke existing clients and tests; it is optional again (the default / receiving warehouse is used).
- The Warehouse form would have refused to move the default to another warehouse (the "one default" check ran before the old default was cleared). Fixed: the database index enforces it, and the save moves it in one transaction.
- The transfer list was paginated without a fixed order (grouped query). Fixed.
- Transactional tests (concurrency and migration tests) wipe tables, which would have left no default warehouse for later tests; the stock engine now creates the Main Warehouse when no warehouse exists at all (as on a fresh installation) and refuses clearly when warehouses exist but none is the default.

**Tests:** 2120 automated tests; the full run passed 2116 with 4 failures (two outdated menu expectations, and the Approval-policy screen placed in the accounts app, which the layering test refuses). Both were fixed (the screen moved to `masterdata`) and the affected tests (architecture, core, accounts, permission matrix rows) re-run and pass; coverage 94 %. New: 24 warehouse/transfer/damage/policy tests (per-warehouse stock limits, inactive warehouses, all-or-nothing transfers, putaway rules, GRN into the receiving area, approval by role and value, no self-approval, re-check of stock on approval, rejection reason, integrity per warehouse), 13 master-framework tests, the warehouse migration forward and backward, and every new URL in the permission matrix for all roles.
**Manual check (built-in browser, demo data, as Manager):** all new pages load; the demo damage report was approved — status *Posted*, ledger movement −5, decided by the Manager, history recorded.

---

## Step 14 — Week 2, part 1: Accounting (2026-11-18)
**Owner request:** "Start week 2".

**Built:** new app `accounting` — Charts Of Accounts (groups, accounts, built-in system chart created on first use), GL voucher types, bank account types, **GL vouchers** (draft → posted → reversed, double entry, maker–checker with no Administrator exemption, control accounts closed to manual entries, reversal instead of deletion), **automatic postings for every stock movement** (D16; receipts at the order price), and the reports **Journal list**, **Ledger** (opening + running balance) and **Trial balance**. Accounting sits below inventory and purchasing in the layering rules, because they post to it.

**Data:** backup with `pg_dump`, migration `accounting 0001`, and one opening inventory voucher for the stock recorded before accounting started. Result on the demo database: trial balance ৳2,149,857.50 = ৳2,149,857.50; Inventory account = stock value at cost.

**Tests:** 22 accounting tests (posting rules, six invalid-voucher cases, maker–checker for Administrators too, reversal, drafts only deletable, staff refused, deactivated account blocks posting, stock postings and their values, GRN at order price, transfers post nothing, trial balance balances, screens), 260 permission-matrix cases. A regression run of every app that moves stock (808 tests) found 4 failures — all tests that expected Accounting to be "Coming soon"; updated to use Sales, which is still planned.

---

## Step 15 — Week 2, part 2: Procurement documents (2026-11-18)
**Built:** purchase requisitions (draft → submitted → approved / rejected → ordered), comparative statements (supplier quotations side by side, cheapest marked, justification when the cheapest is not chosen, choosing creates the draft PO and closes the requisition), purchase invoices (one per GRN, three-way match, posts Dr GRNI / Cr Accounts payable) and supplier payments (allocated to open invoices, never more than outstanding, posts Dr Accounts payable / Cr bank). The four Procurement menus are live; the GRN page links to its invoice.

**Data:** `pg_dump` backup, migration `purchasing 0003` (new tables only). A first attempt at the demo seed invoiced receipts recorded before accounting started, which pushed Goods received not invoiced negative (their value was already in the opening balance). Fixed by a rule in the service (BR-35) and a fresh seed: the dev database was restored from the backup into an empty schema, migrated and re-seeded. Result: trial balance ৳2,311,707.50 = ৳2,311,707.50, GRNI 0, payables ৳80,925, stock ledger consistent.

**Tests:** 38 procurement tests (approval and own-document rules, staff/HR refused, statement rules, cheapest/justification, three-way match, partial receipt invoiced at received quantity, pre-accounting receipt refused, overpayment refused with nothing posted, database check on paid ≤ amount, trial balance, full flow through the screens) and 25 new permission-matrix rows. A test bug found on the way: the `client_for` fixture re-logs one client, so two "clients" in one test share a session — the test logs in again before each person's step.

---

## Step 16 — Week 2, part 3: Sales (2026-11-19)
**Owner request:** "Start Sales".

**Built:** new app `sales` (level 4, beside purchasing): **Customers** (with sales person and credit limit) and the **Sales price chart** on the simple-master framework; **DOC bookings** at the price-chart rate for the hatch date; **Booking distribution** (first come, first served); **Sales orders** for feed (price-chart prices) and DOC (from a confirmed booking, at the booking rate) with approval by another Manager inside the customer's **credit limit**; **Delivery orders** that take the stock out and post cost of goods sold; **Sales invoices** (one per delivery, Dr receivables / Cr sales feed or DOC) with **money receipts** (Dr bank / Cr receivables); the **Sales report** (by item, customer, sales person or type, CSV export). All Sales menus are live; the Distribution module's *Delivery Order* menu opens the same list.

**Decisions:** prices are never typed on orders (they come from the price chart or the booking), so discounts cannot slip in without a price-chart change; `sales.view` is open to store staff, who take orders and dispatch; invoicing, receipts, price changes and approvals stay with Managers and Administrators. A new voucher source *Money receipt* (`accounting 0002`) keeps customer payments apart from invoices in the journal.

**Data:** backup with `pg_dump`, migrations `sales 0001` and `accounting 0002`, demo seed (see doc 02 §5f). Trial balance ৳6,534,282.50 = ৳6,534,282.50; receivables ৳352,000; cost of goods sold ৳582,000 = the delivered bags at cost; stock ledger consistent.

**Tests:** 36 sales tests (price chart dates, credit limit with open orders and unpaid invoices, own-order and staff refusals, chicks kept off feed orders, partial and full delivery with stock and COGS checked, over-delivery and missing stock refused with nothing changed, invoice and DOC sales accounts, receipts partial / full / over / wrong account, database checks, booking rules, first-come-first-served distribution, rejected DOC order returns the booking, full sale through the screens, report groupings) and the Sales rows of the permission matrix. Module and navigation tests that used Sales as the "coming soon" example now use Transportation.

---

## Step 17 — Week 3: Transportation, Distribution, IT Support, reports (2026-11-19)
**Owner request:** "start week 3 while it runs" (the week-2 full regression was running in the background; the new tests were not run against the test database until it finished, and existing templates were not edited during the run).

**Built:**
- **Transportation** (app `transport`, level 3): vehicle types, vehicles with four paper expiry dates, drivers and helpers (employee records; drivers with a licence — database check), the transport schedule with **no double booking** of vehicle or crew, expiring-papers warnings, transport expenses and vehicle rent posted to two new system accounts (6400 Transport costs, 6500 Vehicle rent).
- **Distribution** (app `distribution`, level 4.5): trips carrying dispatched delivery orders; **Vehicle Distribution** (assign vehicle, driver, helper with paper / licence / availability checks and row locks); dispatch, completion with delivered / brought back per stop (Sales delivery orders become *Delivered*), cancellation, and **trip bills** (distance × rate + other charges, posted).
- Transport never imports Distribution: Distribution registers its trips with the transport availability check (`register_busy_check`), so schedules and trips see each other while the layering stays one-way.
- **IT Support** (app `support`): tickets for every employee (own tickets only — others answer 404), the ticket desk for IT (Administrators), resolution required, requester closes or reopens.
- **Reports**: Profit & loss, Balance sheet (with the not-yet-closed result, so it always balances), Distribution report, Transport cost per vehicle, Papers and licences expiring. Every menu of the owner's structure is now built; the "coming soon" behaviour is kept and tested with an injected planned menu.

**Data:** a `pg_dump` before each migration; demo transport data and one completed trip with its bill. Profit & loss on the demo data: income ৳652,000 − expenses ৳637,540 = ৳14,460; balance sheet ৳5,896,742.50 on both sides.

**Tests written:** transport (19), distribution (19), support (10), week-3 reports (6), and permission-matrix rows for every new URL (including the 404 rule for other people's tickets for all five roles). They are run after the week-2 full regression finishes; results are in step 18.

**Fixed on the way:** the step-16 edit of this log had removed the "How to continue" heading; restored.

---

## Step 18 — Week 2 full regression and week 3 test run (2026-11-19)
- **Full regression** of the committed week-2 code: **2,927 passed, 1 failed** of 2,928 (1 h 24 min, JUnit report in `docs/test-results/`). The failure was the layering test reading a week-3 file (edited during the run) against the layer table loaded before the edit — an artefact of building while testing, not a defect.
- **Week-3 run** (layering, the 54 new tests, the new permission-matrix rows, and the accounting, sales, reports and core suites): **938 passed, 0 failed** (15 min).
- Details and the exact commands: [test-results/README.md](test-results/README.md).

---

## Step 19 — System QA (2026-11-19 → 21)
**Owner request:** "Finish QA first" (before the internship report).

- **Found first:** the repository had **no** browser tests, although steps 9–12 said runs included them (DEF-014), and the
  test results of step 18 had never been committed because `.gitignore` hid `docs/test-results/` (DEF-013). Both were
  corrected openly (commit `a7b7540`).
- **Browser tests** (`tests/e2e/`, Playwright + `live_server`): 12 journeys across login, permissions, purchasing, sales with
  the credit limit, maker–checker vouchers, distribution trips, IT tickets, CSV export, script injection, phone layout and
  CSRF. They found **DEF-001** (Stock on hand scrolled sideways at 375 px) — fixed; a sweep of 25 more pages found no other.
- **Exploratory session** (charters EXP-01…05, `tests/exploratory/probe_session.py` on the demo server): 25/25 probes as
  expected, demo data unchanged.
- **Documents** in `docs/qa/`: traceability matrix, defect log (15 defects, all closed), exploratory session notes, test
  summary report.
- **Final full run:** 3,457 passed, 0 failed (1 h 36 min), 93 % coverage overall, 91–100 % on every service and permission
  module.
- **Not done:** Firefox run (browser not installed), large-data timing, tablet width, Lighthouse audit, Postman run,
  fresh-machine setup — listed in the test summary §5.

---

## Step 20 — Publishing and live-site preparation (2026-11-30)
**Owner request:** show the project away from the development PC; prepare it for hosting without changing the password rules.

- Login details removed from the documents and the code; the default password comes only from the environment. The project
  was published on GitHub as a fresh copy.
- **Live settings** (`config/settings/live.py`): DEBUG off, HTTPS only, secure cookies, encrypted database connection
  (`DATABASE_URL`), console logging, Django admin off, static files by WhiteNoise; the site refuses to start with a weak
  key or a wrong database address. `render.yaml`, gunicorn and WhiteNoise added; [deployment guide](13-deployment-guide.md).
- **Checked** in a Linux container with gunicorn on an empty throwaway database (512 MB limit, about 130 MB used):
  migrations, demo data, HTTPS redirect, unknown host refused, secure cookies, login, static files, main pages.
  Not yet deployed to a host.
- **Found:** DEF-016 (demo data skipped procurement unless the Administrator had one fixed ID) — fixed, with a regression test.
- **Found:** hashed static files failed on Bootstrap's missing source map; plain compressed files are used instead.

---

## Step 21 — Support for Vercel (2026-12-01)
**Owner request:** move the demonstration site from Render to Vercel. The hosted database stays the same.

- `vercel.json` (Singapore region, documents and tests left out), `.python-version`; `wsgi.py` and `manage.py` choose the live
  settings on Vercel. On Vercel the live settings use plain static files (the host serves them), accept its host names and do
  not keep database connections open. The Render setup is unchanged.
- Dependencies are now also listed in `pyproject.toml`, because a host may read either file; a test keeps both lists equal.
- **Checked:** clean install from `pyproject.toml` only, static files, migrations and demo data on an empty throwaway database,
  login, main pages, HTTPS redirect, unknown host refused. Not yet run on Vercel itself.

---

## Step 22 — Demonstration site moved to Vercel (2026-12-01)
**Owner request:** deploy on Vercel and remove Render.

- The site runs on Vercel (Singapore) with the same hosted database. Checked without saving anything: public pages, HTTPS,
  refusals (API 401, missing CSRF token 403, source files 404), and as Administrator 111 pages, 69 document pages and 16
  reports without errors; trial balance and balance sheet balanced; stock page fits 375 px. Other roles not checked there.
- `render.yaml`, the Render host name and gunicorn removed; the [deployment guide](13-deployment-guide.md) describes Vercel only.

---

## How to continue (next steps)
1. ~~Masters~~ — done (step 3).
2. ~~Inventory~~ — done (step 4).
3. ~~Procurement~~ — done (step 5). ~~Store requisitions~~ — done (step 6).
4. ~~Enterprise Upgrade Phases 1–3~~ — done (steps 8, 10, 11). ~~Week 1~~ (step 13), ~~week 2~~ (steps 14–16) and ~~week 3 build~~ (step 17) of the [structure plan](Project_Structure_Plan.md) — every menu of the owner's structure is built.
5. ~~Week 2 full regression and week 3 tests~~ — done (step 18).
6. ~~System QA~~ — done (step 19); remaining gaps in docs/qa/test-summary-report.md §5.
7. **Defence material** — report and slides.
