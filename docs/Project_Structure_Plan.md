# Project Structure Plan — Provita Feed Limited ERP (10 modules, 3 weeks)

**Status:** Week 1 done (2026-11-17, [development log step 13](10-development-log.md)). Owner's structure received 2026-11-15; this plan maps it onto what is already built and schedules the rest. It **replaces the module list** of [Enterprise_Upgrade_Plan.md](Enterprise_Upgrade_Plan.md) §2 and its phases 4–8 (quality rules, architecture, testing standard and the warm theme stay as they are).

| Item | Decision |
|---|---|
| Company | **Provita Feed Limited** (one company) |
| Project | **Provita Feed & Chicks** (one project) |
| Dashboard | **10 module tiles**, in the owner's order. Every module and menu is shown from day one; menus not built yet are marked **Coming soon** (this replaces decision D22, which hid them) |
| Deadline | 3 weeks from 2026-11-16 (≈ 5 December 2026) |
| Tables | Column headings in the module's colour (owner request 2026-11-15) |

Legend: ✅ built and tested · 🔁 built, renamed / regrouped · 🆕 to build (week shown).

---

## 1. Module map

### 1. Administration
| Menu | Status | Notes |
|---|---|---|
| Users | ✅ | Login accounts (was "User accounts") |
| HRM Employee Info | ✅ | Employee records; Departments, Designations and the Employee directory open from this page |
| Permissions | ✅ wk 1 | The permission matrix (split from today's "Roles & permissions" page) |
| Roles | ✅ wk 1 | Roles with their users and permission counts |
| Warehouse | ✅ wk 1 | Warehouse master (code, name, type, location, in-charge). Basis for stock per warehouse |
| Approval Policies | ✅ wk 1 | Which documents need approval, by which role, from which amount (replaces today's fixed rules, same defaults) |

### 2. Inventory
| Menu | Status | Notes |
|---|---|---|
| Stock on hand | ✅ | Gains a warehouse filter in week 1 |
| Stock Ledger inquiry | ✅ | Gains a warehouse filter |
| Stock adjustment | ✅ | |
| Stock putaway | ✅ wk 1 | Move received goods from the receiving area into a storage warehouse (linked to the GRN) |
| Stock damage | ✅ wk 1 | Record damaged / expired stock with reason and approval; list of damages |
| Stock Transfer | ✅ wk 1 | Transfer between warehouses (out of one, into the other, in one transaction) |
| Inventory report | 🔁 | Low stock, stock movements, stock valuation (built in Phase 3) |

Store requisitions and the direct stock issue stay available from **Stock on hand** (buttons), so no working feature is lost.

### 3. Master
| Menu | Status | Notes |
|---|---|---|
| Item group | ✅ wk 1 | Top level above categories (e.g. Feed, Chicks, Medicine, Packaging) |
| Item category | ✅ | Categories gain an item group; the **Items** list opens from here |
| Sales people | ✅ wk 1 | Sales officers/territories, linked to an employee record |
| Supplier | ✅ | |
| Banks | ✅ wk 1 | Bank and branch master (used by accounts and payments) |
| Terms & Conditions | ✅ wk 1 | Reusable T&C texts for purchase orders and sales documents |

### 4. Accounting (week 2)
| Menu | Status | Notes |
|---|---|---|
| Bank account types | ✅ wk 2 | Current, savings, … |
| GL voucher types | ✅ wk 2 | Journal, payment, receipt, contra — with number prefixes |
| Charts Of Accounts | ✅ wk 2 | Groups and ledger accounts (assets, liabilities, equity, income, expenses) |
| GL voucher | ✅ wk 2 | Double-entry voucher: debits = credits, draft → posted (maker ≠ checker, D15), reversal instead of delete |
| Journal List | ✅ wk 2 | All posted entries with filters; ledger and trial balance views |

Purchase invoices, supplier payments, sales invoices and receipts post their vouchers automatically (D16).

### 5. Procurement
| Menu | Status | Notes |
|---|---|---|
| Purchase requisition | ✅ wk 2 | Request to buy → approval (approval policy) → converted into RFQ/PO |
| Comparative Statement | ✅ wk 2 | Supplier quotations side by side for a requisition; select the winner → PO |
| Purchase Order | ✅ | |
| Goods receive (GRN) | ✅ | Receives into a chosen warehouse from week 1 |
| Purchase Invoice | ✅ wk 2 | Supplier bill against a GRN (3-way match: PO, GRN, invoice) → payable voucher |
| Supplier payments | ✅ wk 2 | Pay invoices (bank / cash) → payment voucher |
| Procurement Report | 🔁 | Purchase summary (Phase 3) + payables report |

### 6. Sales (week 2)
| Menu | Status | Notes |
|---|---|---|
| Sales price chart | ✅ wk 2 | Price per item with effective date |
| Doc Booking | ✅ wk 2 | Advance booking of day-old chicks (DOC) by customers for a hatch date |
| Booking distribution | ✅ wk 2 | Allocate the available chicks of a hatch to bookings |
| Sales order - Feed | ✅ wk 2 | Order → approval (policy) → delivery order |
| Sales order - DOC | ✅ wk 2 | Order from a confirmed booking |
| Delivery Order | ✅ wk 2 | Goods leave the warehouse (stock out) |
| Sales Invoice | ✅ wk 2 | Invoice → receivable voucher |
| Sales report | ✅ wk 2 | Sales by item, customer, sales person, period |

**Customers** (dealers, farmers, corporate buyers with credit limits) is an extra menu at the top of Sales, as the owner agreed on 2026-11-17. Sales invoices also take **money receipts** (customer payments), so receivables can be collected.

### 7. Distribution (week 3)
| Menu | Status | Notes |
|---|---|---|
| Delivery Order | ✅ wk 2–3 | The same delivery orders as in Sales; a completed trip marks them Delivered |
| Distribution Trips | ✅ wk 3 | Group delivery orders on a vehicle and route; confirm delivery |
| Distribution report | ✅ wk 3 | Deliveries per trip, route, customer, on time / late |

### 8. Transportation (week 3)
| Menu | Status | Notes |
|---|---|---|
| Transport registration | ✅ wk 3 | Vehicles: number, type, capacity, owned / rented, documents with expiry dates |
| Vehicle type | ✅ wk 3 | Truck, pickup, covered van, … |
| Transport employee | ✅ wk 3 | Drivers and helpers (linked to employee records), licence expiry |
| Transport Schedule | ✅ wk 3 | Planned vehicle availability; no double booking of a vehicle or driver |
| Vehicle Distribution | ✅ wk 3 | Assign vehicles to distribution trips |
| Trip bill | ✅ wk 3 | Bill per trip (distance, rate) |
| Transport expense | ✅ wk 3 | Fuel, tolls, repairs per vehicle / trip |
| Transport rent | ✅ wk 3 | Rent for hired vehicles |
| Transport report | ✅ wk 3 | Cost per vehicle / trip, documents expiring |

### 9. Reports (filled as modules are built)
| Menu | Status | Contains |
|---|---|---|
| Inventory report | 🔁 | Low stock, movements, valuation (built) + transfers, damages |
| Master report | ✅ wk 1 | Item list, supplier list, banks |
| Account report | ✅ wk 2–3 | Journal, ledger, trial balance, profit & loss, balance sheet |
| Procurement report | 🔁 | Purchase summary (built) + payables |
| Sales report | ✅ wk 2 | By item, customer, sales person or feed / DOC |
| Distribution report | ✅ wk 3 | Trips, deliveries made / brought back, distance, cost |
| Transport report | ✅ wk 3 | Cost per vehicle; papers and licences expiring |

### 10. IT Support (week 3)
| Menu | Status | Notes |
|---|---|---|
| My tickets | ✅ wk 3 | Any employee raises a ticket (category, priority) and sees only their own |
| Ticket desk | ✅ wk 3 | IT (Administrators): assign, start, resolve; the requester closes or reopens |

---

## 2. How three weeks is realistic

About 45 new menus is far more than the first 3 phases. Three things make it possible without lowering quality where it matters:

1. **A reusable "simple master" framework** (like the Phase 3 report framework): one definition = list with search, colour-headed table, create/edit form, activate/deactivate, audit log and permission check. It covers about 15 menus (warehouses, item groups, sales people, banks, T&C, bank account types, voucher types, vehicle types, transport employees…).
2. **Depth where it counts.** Full workflow, business rules, concurrency and tests for the flows the defence will show: stock per warehouse (transfer, putaway, damage), purchase invoice → payment, GL vouchers (double entry), sales order → delivery → invoice, DOC booking, trips.
3. **Every menu visible from day one** as "Coming soon", so the structure is always complete. If time runs short, the remaining menus stay marked and documented, never half-working.

## 3. Schedule

| Week | Dates | Build | Result to review |
|---|---|---|---|
| 1 | 16–21 Nov | Structure (today); simple-master framework; Master (item group, sales people, banks, T&C); Administration (warehouse, approval policies, roles / permissions split); **stock per warehouse** (transfer, putaway, damage, GRN into a warehouse) | Inventory and Master complete |
| 2 | 23–28 Nov | **Accounting** (COA, voucher types, GL voucher, journal list, ledger, trial balance); Procurement (purchase requisition, comparative statement, purchase invoice, supplier payments, auto vouchers); **Sales** (customers, price chart, DOC booking + distribution, sales orders, delivery order, invoice) | Money flows end to end |
| 3 | 30 Nov – 5 Dec | Distribution (trips); Transportation (all 9 menus); IT Support; Reports hub; full regression, browser tests, QA documents, report/slides | Defence-ready |

The owner reviews at the end of each week; within a week, work continues without waiting.

## 4. Decisions needed from the owner
Answered by the owner on 2026-11-17 ("Yes, start week 1" — the recommendations): items stay inside *Item category*; **Customers** will be a menu under Sales; existing stock moved into the **Main Warehouse**; *Activity log* and *Store requisitions* stay in the menus.
