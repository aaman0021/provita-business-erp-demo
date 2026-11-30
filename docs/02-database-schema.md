# 02 — Database Schema Proposal

**Status:** Proposal for review. No models or migrations have been created.
**Database:** PostgreSQL. Every table also gets Django's automatic `id` primary key (BigAutoField).

---

## 1. Design principles

1. **The stock ledger is the source of truth.** Every change to stock is an unchangeable `StockMovement` row. `Product.quantity_on_hand` is a stored copy of the running total, kept for speed. It is updated in the **same transaction** as the movement, while the product row is locked.
2. **Deactivate, don't delete.** Products, suppliers, categories and users have `is_active`. Foreign keys to them use `on_delete=PROTECT`, so referenced data can never be deleted by accident.
3. **Money uses `Decimal`** (`NUMERIC(12,2)`), never float.
4. **Quantities are whole numbers** (`PositiveIntegerField`) — see decision D4.
5. **One warehouse / location** — see decision D3. No location tables.
6. **Timestamps are stored in UTC** (`USE_TZ = True`) and shown in local time.
7. **Important rules are also database constraints** (CHECK, UNIQUE), so a bug in the code cannot quietly corrupt data.

---

## 2. Entity-relationship diagram

```mermaid
erDiagram
    USER ||--o{ PRODUCT : "created_by"
    USER ||--o{ STOCK_MOVEMENT : "performed_by"
    USER ||--o{ PURCHASE_ORDER : "created_by / approved_by"
    USER ||--o{ GOODS_RECEIPT : "received_by"
    USER |o--o{ ACTIVITY_LOG : "actor"

    CATEGORY ||--o{ PRODUCT : contains
    SUPPLIER |o--o{ PRODUCT : "preferred supplier"
    SUPPLIER ||--o{ PURCHASE_ORDER : "ordered from"

    PURCHASE_ORDER ||--|{ PURCHASE_ORDER_LINE : has
    PRODUCT ||--o{ PURCHASE_ORDER_LINE : "ordered as"

    PURCHASE_ORDER ||--o{ GOODS_RECEIPT : "received via"
    GOODS_RECEIPT ||--|{ GOODS_RECEIPT_LINE : has
    PURCHASE_ORDER_LINE ||--o{ GOODS_RECEIPT_LINE : "fulfilled by"

    PRODUCT ||--o{ STOCK_MOVEMENT : "ledger of"
    GOODS_RECEIPT_LINE |o--o| STOCK_MOVEMENT : "creates"
```

---

## 3. Entities

### 3.1 `accounts.User` (custom user model — decision D2)
Extends Django's `AbstractUser`. **It must exist before the first migration** — switching to a custom user model later is painful.

| Field | Type | Rules |
|---|---|---|
| employee_id | varchar(20) | **login identifier**; unique; stored upper-case; letters, digits and `-` only (for example `PG-1234`); assigned by an Administrator |
| employee_record | FK → `accounts.Employee`, one-to-one | the HR record of this login (Phase 2; replaces the free-text department/designation columns) |
| first_name, last_name | varchar | |
| email | varchar | optional; unique if provided (case-insensitive) |
| password | varchar | Django hash (PBKDF2 by default) |
| role | varchar(20) | choices: `ADMIN`, `MANAGER`, `STAFF`; required |
| is_active | bool | false = cannot log in; any open session stops working on the next request |
| failed_login_count | small int | default 0; used by the login throttle |
| locked_until | timestamptz | nullable |
| must_change_password | bool | true after an admin sets a temporary password |
| last_login, date_joined | timestamptz | Django default |

`is_staff` / `is_superuser` are used **only** for Django's own admin site (developer access). They are not part of the business roles.

### 3.2 `catalog.Category`
| Field | Type | Rules |
|---|---|---|
| name | varchar(100) | unique, case-insensitive (`UniqueConstraint(Lower('name'))`) |
| description | text | optional |
| is_active | bool | default true |
| created_at / updated_at | timestamptz | auto |

### 3.3 `catalog.Product`
| Field | Type | Rules |
|---|---|---|
| sku | varchar(32) | unique; stored upper-case and trimmed; allowed characters `A–Z 0–9 - _` |
| name | varchar(200) | required |
| description | text | optional |
| category | FK → Category | `PROTECT`; required |
| preferred_supplier | FK → Supplier | `SET_NULL`; optional |
| unit | varchar(10) | choices: `PCS`, `BOX`, `KG`, `L`, `M`, `PACK` |
| cost_price | numeric(12,2) | `CHECK >= 0` |
| selling_price | numeric(12,2) | `CHECK >= 0` |
| reorder_level | positive int | default 0; stock is "low" when on hand ≤ reorder level |
| quantity_on_hand | int | `CHECK >= 0`; **changed only by inventory services** |
| is_active | bool | default true |
| created_by | FK → User | `PROTECT` |
| created_at / updated_at | timestamptz | auto |

Indexes: `sku` (unique), `name`, `category_id`, `is_active`.

### 3.4 `suppliers.Supplier`
| Field | Type | Rules |
|---|---|---|
| code | varchar(20) | unique; upper-case (for example `SUP-001`) |
| name | varchar(200) | required; unique (case-insensitive) |
| contact_person | varchar(150) | optional |
| email | varchar | optional; must be a valid email |
| phone | varchar(30) | optional; digits, spaces, `+ - ( )` only |
| address | text | optional |
| notes | text | optional |
| is_active | bool | default true |
| created_at / updated_at | timestamptz | auto |

### 3.5 `inventory.StockMovement` (append-only ledger)
| Field | Type | Rules |
|---|---|---|
| product | FK → Product | `PROTECT` |
| movement_type | varchar(20) | `RECEIPT`, `ISSUE`, `ADJUSTMENT_IN`, `ADJUSTMENT_OUT` |
| quantity | int | **signed**: positive for RECEIPT / ADJUSTMENT_IN, negative for ISSUE / ADJUSTMENT_OUT; `CHECK quantity <> 0` |
| balance_after | int | on-hand quantity right after this movement; `CHECK >= 0` |
| reason | varchar(30) | choices: `PURCHASE`, `DISPATCH`, `INTERNAL_USE`, `COUNT_CORRECTION`, `DAMAGED`, `EXPIRED`, `OPENING_BALANCE`, `OTHER` |
| note | varchar(500) | required when reason = `OTHER` |
| receipt_line | OneToOne → GoodsReceiptLine | nullable; set only for `RECEIPT` |
| performed_by | FK → User | `PROTECT` |
| created_at | timestamptz | auto; indexed |

Database CHECK: the sign of `quantity` must match `movement_type`.
The application has no update or delete for this table (the model's `save()` refuses updates; Django admin is read-only).

### 3.6 `purchasing.PurchaseOrder`
| Field | Type | Rules |
|---|---|---|
| po_number | varchar(20) | unique; generated as `PO-{YYYY}-{id:05d}` right after insert |
| supplier | FK → Supplier | `PROTECT`; supplier must be active when the PO is created/submitted |
| status | varchar(20) | `DRAFT`, `SUBMITTED`, `APPROVED`, `PARTIALLY_RECEIVED`, `RECEIVED`, `CLOSED`, `CANCELLED` |
| order_date | date | default today |
| expected_date | date | optional; `CHECK expected_date >= order_date` |
| notes | text | optional |
| created_by | FK → User | `PROTECT` |
| submitted_at | timestamptz | nullable |
| approved_by | FK → User | nullable, `PROTECT` |
| approved_at | timestamptz | nullable |
| rejection_reason | varchar(500) | last rejection reason (full history is in ActivityLog) |
| closed_or_cancelled_by | FK → User | nullable |
| closed_or_cancelled_at | timestamptz | nullable |
| close_cancel_reason | varchar(500) | required for CLOSED and CANCELLED |
| created_at / updated_at | timestamptz | auto |

The total amount is **calculated** from the lines (Σ quantity_ordered × unit_cost). It is not stored, so it can never be out of date.

### 3.7 `purchasing.PurchaseOrderLine`
| Field | Type | Rules |
|---|---|---|
| purchase_order | FK → PurchaseOrder | `CASCADE` (lines can only be removed while the PO is DRAFT) |
| product | FK → Product | `PROTECT`; must be active when added |
| quantity_ordered | positive int | `CHECK > 0` |
| unit_cost | numeric(12,2) | `CHECK >= 0`; defaults to the product's cost_price |
| quantity_received | int | default 0; `CHECK 0 <= quantity_received <= quantity_ordered` |

Unique together: (`purchase_order`, `product`) — a product appears only once on a PO.

### 3.8 `purchasing.GoodsReceipt` and `GoodsReceiptLine`
**GoodsReceipt**
| Field | Type | Rules |
|---|---|---|
| purchase_order | FK → PurchaseOrder | `PROTECT` |
| receipt_number | varchar(20) | unique, `GR-{YYYY}-{id:05d}` |
| received_by | FK → User | `PROTECT` |
| received_at | timestamptz | auto |
| supplier_reference | varchar(50) | optional (supplier's delivery note number) |
| note | text | optional |

**GoodsReceiptLine**
| Field | Type | Rules |
|---|---|---|
| receipt | FK → GoodsReceipt | `CASCADE` |
| po_line | FK → PurchaseOrderLine | `PROTECT` |
| quantity_received | positive int | `CHECK > 0`; must not exceed what is still outstanding on the PO line |

Every GoodsReceiptLine creates exactly one `StockMovement` of type `RECEIPT`.

### 3.9 `audit.ActivityLog` (append-only)
| Field | Type | Rules |
|---|---|---|
| actor | FK → User | `SET_NULL`, nullable (empty for failed logins with an unknown Employee ID) |
| actor_employee_id | varchar(20) | copy of the Employee ID at the time, kept even if the user changes later |
| action | varchar(30) | `LOGIN`, `LOGIN_FAILED`, `LOGOUT`, `ACCOUNT_LOCKED`, `CREATE`, `UPDATE`, `DEACTIVATE`, `REACTIVATE`, `ROLE_CHANGE`, `PASSWORD_RESET`, `STOCK_ISSUE`, `STOCK_ADJUST`, `PO_SUBMIT`, `PO_APPROVE`, `PO_REJECT`, `PO_RECEIVE`, `PO_CLOSE`, `PO_CANCEL`, `EXPORT` |
| entity_type | varchar(50) | for example `Product`, `PurchaseOrder`; empty for login events |
| entity_id | varchar(50) | |
| entity_repr | varchar(200) | readable label at the time (for example `SKU-0001 Blue Pen`) |
| changes | jsonb | `{field: [old, new]}` for updates; **never contains passwords or tokens** |
| ip_address | inet | nullable |
| created_at | timestamptz | auto; indexed |

Indexes: `created_at`, (`entity_type`, `entity_id`), `actor_id`, `action`.

### 3.10 Third-party tables
- `authtoken_token` (DRF TokenAuthentication) — only if decision D1 is approved.
- Django's own tables: sessions, content types, permissions, admin log, migrations.

---

## 4. Relationship summary

| Relationship | Cardinality | On delete |
|---|---|---|
| Category → Product | 1 : N | PROTECT |
| Supplier → Product (preferred) | 0..1 : N | SET_NULL |
| Supplier → PurchaseOrder | 1 : N | PROTECT |
| PurchaseOrder → PurchaseOrderLine | 1 : 1..N | CASCADE (DRAFT only) |
| Product → PurchaseOrderLine | 1 : N | PROTECT |
| PurchaseOrder → GoodsReceipt | 1 : N | PROTECT |
| GoodsReceipt → GoodsReceiptLine | 1 : 1..N | CASCADE |
| PurchaseOrderLine → GoodsReceiptLine | 1 : N (partial deliveries) | PROTECT |
| GoodsReceiptLine → StockMovement | 1 : 1 | PROTECT |
| Product → StockMovement | 1 : N | PROTECT |
| User → (most tables) | 1 : N | PROTECT (users are deactivated, never deleted) |
| User → ActivityLog | 0..1 : N | SET_NULL |

---

## 5. Invariants that tests will check

| ID | Invariant |
|---|---|
| INV-1 | For every product: `quantity_on_hand == SUM(stock_movement.quantity)` |
| INV-2 | For every product: `quantity_on_hand >= 0` |
| INV-3 | For every PO line: `quantity_received == SUM(goods_receipt_line.quantity_received)` and `0 <= quantity_received <= quantity_ordered` |
| INV-4 | PO status matches its lines: `RECEIVED` ⇔ every line fully received; `PARTIALLY_RECEIVED` ⇔ some, but not all, received |
| INV-5 | The latest movement's `balance_after` equals the product's `quantity_on_hand` |
| INV-6 | Stock movements and activity log rows are never updated or deleted |

INV-1, INV-3 and INV-5 are also checked by the `check_stock_integrity` management command.

---

## 5a. Changes made during implementation (steps 5–6)
- `PurchaseOrder.status` has an explicit **REJECTED** value; approval and rejection are recorded in `decided_by` / `decided_at`; cancel and close in `closed_by` / `closed_at` / `close_reason`.
- The link between a receipt and stock is stored on the receipt side: `GoodsReceiptLine.stock_movement` (one-to-one) instead of `StockMovement.receipt_line`, so the inventory app does not depend on procurement.
- `GoodsReceipt` has `received_date`, `delivery_challan_no`, `vehicle_no`, `driver_name`, `driver_phone` and `remarks`.
- New tables for store requisitions: `StoreRequisition` (SR number, requested by, department, purpose, needed-by date, status and decision fields), `RequisitionLine` (product, quantity requested/issued, remarks; issued ≤ requested), `StoreIssue` (SI number, issued date, issued by) and `StoreIssueLine` (one-to-one link to its ISSUE stock movement).

## 5b. Changes in Enterprise Upgrade Phase 2 — HR records (2026-11-14)
| Table | Key fields | Rules |
|---|---|---|
| `accounts.Department` | code (unique, capitals), name (unique ignoring case), parent (self, optional), description, is_active | No loops in the parent chain; cannot be deactivated while it has working employees or active sub-departments (BR-24) |
| `accounts.Designation` | title (unique ignoring case), description, is_active | Cannot be deactivated while working employees hold it (BR-24) |
| `accounts.Employee` | employee_id (unique), full_name, department, designation, reports_to (self), email (unique ignoring case when set), phone, joining_date, status (Active / On leave / Resigned / Terminated, DB check constraint) | Never deleted. Leavers' logins are deactivated (BR-23). Reporting lines cannot loop |
| `accounts.User` | + `employee_record` (one-to-one, PROTECT); − `department`, − `designation` | `User.employee_id` = `employee_record.employee_id`; name and email kept identical (BR-25). New roles `HR_OFFICER`, `EMPLOYEE` added to the role check constraint |

**Migrations:** `0002_hr_records` (new tables, link column, role constraint) → `0003_move_hr_data_to_employee_records` (data: each distinct department/designation text becomes a record, each account gets an Employee record; reversible) → `0004_drop_user_text_department` (drops the two text columns). Tested forward and backward on PostgreSQL (`apps/accounts/tests/test_hr_migration.py`). The development database was backed up with `pg_dump` before migrating (decision D20).

## 5c. Changes in week 1 of the structure plan — warehouses, stock documents, masters (2026-11-17)
| Table | Key fields | Rules |
|---|---|---|
| `inventory.Warehouse` | code, name (unique ignoring case), kind (Storage / Receiving area), location, in charge (Employee), is_default, is_active | One default (partial unique index), which must be an active storage warehouse |
| `inventory.StockBalance` | warehouse, product, quantity ≥ 0 | One row per warehouse and product; changed only by the inventory services, with the ledger movement |
| `inventory.StockMovement` | + `warehouse` (required), + `warehouse_balance_after` ≥ 0; new types `TRANSFER_IN` (+) / `TRANSFER_OUT` (−); new reasons `TRANSFER`, `PUTAWAY` | Sign constraint extended; `balance_after` stays the product total |
| `inventory.StockTransfer` / `StockTransferLine` | number (TRF-… / PUT-…), kind, from / to warehouse, date, reference, note, status (Waiting for approval / Posted / Rejected), decided by/at/note; lines: product, quantity, out- and in-movement (one-to-one) | Two different warehouses (check constraint); one line per item |
| `inventory.StockDamage` | number (DMG-…), warehouse, product, quantity, reason (Damaged / Expired), note, date, status, movement (one-to-one), decided by/at/note | Posted as ADJUSTMENT_OUT |
| `purchasing.GoodsReceipt` | + `warehouse` (required) | Normally a receiving area |
| `accounts.ApprovalPolicy` | document type (unique), requires approval, approver role, from value ≥ 0, note, is_active | Built-in defaults when none is active |
| `catalog.ItemGroup` | code, name (unique ignoring case), description, is_active; `Category.item_group` (optional) | |
| `masterdata.Bank` | code, name, branch (bank + branch unique ignoring case), routing number (9 digits), SWIFT (8/11), address | |
| `masterdata.TermsAndConditions` | title (unique ignoring case), used on (Purchase / Sales / Both), text | |
| `masterdata.SalesPerson` | employee (one-to-one), territory, monthly target ≥ 0 | Working employees only |

**Migrations:** `inventory 0002` (new tables; warehouse columns optional) → `inventory 0003` (data: creates **WH-MAIN Main Warehouse** as the default, puts every existing movement in it with its warehouse balance, one balance per product = quantity on hand; reversible) → `inventory 0004` (warehouse columns required); `purchasing 0002` (receipts linked to WH-MAIN). Tested forward and backward on PostgreSQL (`apps/inventory/tests/test_warehouse_migration.py`); the development database was backed up with `pg_dump` first (D20) and `check_stock_integrity` was clean afterwards.

## 5d. Week 2 — accounting (2026-11-18)
| Table | Key fields | Rules |
|---|---|---|
| `accounting.AccountGroup` | code, name, type (asset / liability / equity / income / expense) | The group decides the account type |
| `accounting.Account` | code, name, group, control, system, bank/cash, bank, bank account type, account number | System accounts are created on first use; control accounts take system postings only |
| `accounting.BankAccountType`, `accounting.VoucherType` | code, name (+ nature, number prefix) | SJ = system journal |
| `accounting.Voucher` | number, type, date, narration, status (Draft / Posted / Reversed), source (Manual, Goods receipt, Stock, …), source document, reversal_of (one-to-one), created/posted by and at | |
| `accounting.VoucherLine` | voucher, account, debit, credit, description | Check constraint: exactly one side > 0 |

Migration `accounting 0001` only adds tables. The development database was backed up first; the demo seed posted one **opening inventory voucher** (Dr Inventory / Cr Owner's capital) for the stock recorded before accounting started, so the Inventory account equals the stock value (৳2,149,857.50 on 2026-11-18) and the trial balance balances.

## 5e. Week 2 — procurement documents (2026-11-18)
| Table | Key fields | Rules |
|---|---|---|
| `purchasing.PurchaseRequisition` / `PRLine` | number, department, purpose, needed by, status, created/decided by and at, decision note / product, quantity | One line per product |
| `purchasing.ComparativeStatement` | number, requisition (one-to-one), status (Open / Decided), chosen quotation, justification, purchase order (one-to-one) | |
| `purchasing.Quotation` / `QuotationLine` | statement, supplier, reference, delivery days / requisition line, unit price | One quotation per supplier; one price per line |
| `purchasing.PurchaseInvoice` | number, supplier, goods receipt (one-to-one), supplier invoice no., invoice and due date, amount, paid amount, status, voucher | Unique (supplier, invoice no.); amount > 0; 0 ≤ paid ≤ amount; due ≥ invoice date |
| `purchasing.SupplierPayment` / `PaymentAllocation` | number, supplier, date, bank/cash account, reference, amount, voucher / payment, invoice, amount | Amounts > 0; one allocation per invoice per payment |

Migration `purchasing 0003` only adds tables (backup taken first). Demo data: one requisition taken through a 3-supplier comparative statement to a received order, its invoice (৳161,850) and a part payment (৳80,925); one requisition waiting for approval. Trial balance on 2026-11-18: ৳2,311,707.50 = ৳2,311,707.50.

## 5f. Week 2 — sales (2026-11-19)
| Table | Key fields | Rules |
|---|---|---|
| `sales.Customer` | code, name, type (dealer / farmer / corporate), phone, address, sales person, credit limit, active | Deactivated, never deleted; not while it has open orders or bookings |
| `sales.SalesPrice` | item, price, effective from, note, active | Unique (item, date); price > 0 |
| `sales.DocBooking` | number, customer, chick item, hatch date, quantity, rate, advance, allocated quantity, status | allocated ≤ quantity; rate > 0 |
| `sales.SalesOrder` / `SalesOrderLine` | number, kind (feed / DOC), customer, date, warehouse, booking (DOC only), status, decided by / item, quantity, unit price, delivered | Booking only on DOC orders; delivered ≤ ordered; one line per item |
| `sales.DeliveryOrder` / `DeliveryLine` | number, order, warehouse, date, vehicle, driver, status / order line, quantity, stock movement | quantity > 0 |
| `sales.SalesInvoice` | number, customer, delivery (one-to-one), dates, amount, received, status, voucher | 0 ≤ received ≤ amount; due ≥ invoice date |
| `sales.MoneyReceipt` | number, invoice, date, bank/cash account, reference, amount, voucher | amount > 0 |

Migrations `sales 0001` (new tables) and `accounting 0002` (new voucher source *Money receipt*), after a backup. Demo data: five fictional customers, finished feed and chick items with opening stock and a price chart, one feed sale delivered, invoiced (৳652,000) and part paid (৳300,000), one order waiting for approval, one draft, five DOC bookings (one hatch distributed and ordered). Trial balance on 2026-11-19: ৳6,534,282.50 = ৳6,534,282.50.

## 5g. Week 3 — transportation, distribution, IT support (2026-11-19)
| Table | Key fields | Rules |
|---|---|---|
| `transport.VehicleType` | code, name, typical capacity | Master |
| `transport.Vehicle` | registration no. (unique), type, owned / hired, owner, capacity, fitness / tax token / insurance / route permit expiry | Hired vehicles name the owner |
| `transport.TransportEmployee` | employee (one-to-one), driver / helper, licence no. and expiry | Check: drivers have a licence |
| `transport.TransportSchedule` | vehicle, driver, start, end, purpose, status | end ≥ start |
| `transport.TransportExpense`, `transport.TransportRent` | number, vehicle, date / period, category, amount, paid from, voucher | amount > 0; rent period in order |
| `distribution.Trip` | number, date, route, vehicle, driver, helper, status, distance | Vehicle and driver required once assigned; helper ≠ driver |
| `distribution.TripStop` | trip, delivery order, sequence, delivered (yes / brought back / not yet) | One stop per delivery per trip |
| `distribution.TripBill` | number, trip (one-to-one), distance, rate per km, other charges, amount, paid from, voucher | amounts valid |
| `support.Ticket`, `support.TicketComment` | number, title, description, category, priority, status, requester, assignee, resolution / author, text | Resolved needs a resolution; assigned needs an assignee |

Migrations `transport 0001`, `distribution 0001`, `support 0001`, `accounting 0003` (voucher source *Transport cost*) — new tables only, each after a backup. Two system accounts are added on first use: 6400 Transport costs, 6500 Vehicle rent. Demo data: three vehicle types, four vehicles (one hired, one with insurance expiring in 12 days), one driver, one booking, fuel and toll expenses, one month's rent, and one completed trip with its bill.

## 6. Deliberately not modelled (scope control)

Multiple companies/warehouses/projects or bin locations (putaway), purchase requisitions and comparative statements, quality inspection before GRN, purchase invoices, returns and supplier payments, import purchases and foreign currency, batch/lot/expiry tracking, serial numbers, sales orders and customers, invoices and payments, tax, multiple currencies, unit conversions (box ↔ pieces), product images, supplier price lists (a `ProductSupplier` link table). Each of these can be listed as "future work" in the defence report.
