# 03 — User Roles & Permission Matrix

**Status:** Draft for review.

---

## 1. Roles

| Role | Code | Who it represents | Main responsibilities |
|---|---|---|---|
| Administrator | `ADMIN` | System owner / IT administrator | User accounts and roles, full access to business data, full activity log |
| Manager | `MANAGER` | Operations / procurement manager | Master data (products, suppliers), approving purchases, reports, stock value |
| Inventory Staff | `STAFF` | Warehouse / store staff | Daily stock work: receiving goods, issuing stock, adjustments, raising purchase requests |
| HR Officer | `HR_OFFICER` | Human-resources staff (added in Phase 2) | Employee records, departments, designations, employment status; own store requisitions |
| General Employee | `EMPLOYEE` | Any other employee who needs a login (added in Phase 2) | Employee directory, own profile, own store requisitions |

Each user has **exactly one** role. **Default deny:** the two Phase 2 roles have no access to Masters, Inventory stock, Procurement, user accounts or roles unless a row below says so; the permission-matrix test checks this for every URL.

---

## 2. How permissions are enforced (server-side)

1. **One source of truth.** `apps/accounts/permissions.py` holds a dictionary that maps each *action* (for example `purchase.approve`) to the roles allowed to perform it, plus optional checks on the specific object (for example "the PO must be SUBMITTED and must not have been created by this user").
2. **Every web view** uses a `@require_permission("action")` decorator (or a class mixin). **Every API view** uses a DRF permission class that calls the same `can()` function.
3. **Every service function** gets the acting user and checks the rules for that object again, so a forgotten check in a view still cannot change data incorrectly.
4. **Templates** use the same `can()` function only to *hide* buttons. Hiding a button is for convenience — it is **never** relied on for security.
5. **Responses:** not logged in → redirect to login (web) / `401` (API). Logged in but not allowed → `403` page / `403` JSON. Allowed role but wrong object state (for example approving a DRAFT PO) → error message and redirect (web) / `409 Conflict` (API).
6. **All changes use POST.** No GET request ever changes data.
7. **Role changes and deactivation take effect immediately**, because the role is read from the database on every request.

---

## 3. Permission matrix

Legend: ✅ allowed · ❌ denied · ◐ allowed with conditions (see notes)

### 3.1 Authentication & User Management
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| Log in (Employee ID + password) / log out | — | ✅ | ✅ | ✅ |
| View own profile, change own password | `account.self` | ✅ | ✅ | ✅ |
| List / view users | `user.view` | ✅ | ❌ | ❌ |
| Create user | `user.create` | ✅ | ❌ | ❌ |
| Edit user details | `user.update` | ✅ | ❌ | ❌ |
| Change a user's role | `user.change_role` | ◐ ¹ | ❌ | ❌ |
| Deactivate / reactivate user | `user.deactivate` | ◐ ¹ | ❌ | ❌ |
| Set a temporary password | `user.reset_password` | ✅ | ❌ | ❌ |

¹ An admin cannot change their own role or deactivate themselves, and the **last active administrator** cannot be demoted or deactivated.

### 3.2 Dashboard
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View dashboard | `dashboard.view` | ✅ | ✅ | ✅ |
| See stock value / spending figures | `finance.view` | ✅ | ✅ | ❌ |

### 3.3 Product Management
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View products and categories | `product.view` | ✅ | ✅ | ✅ |
| Create / edit category | `category.manage` | ✅ | ✅ | ❌ |
| Create product | `product.create` | ✅ | ✅ | ❌ |
| Edit product details (name, prices, reorder level…) | `product.update` | ✅ | ✅ | ❌ |
| Deactivate / reactivate product | `product.deactivate` | ◐ ² | ◐ ² | ❌ |
| Edit `quantity_on_hand` directly | — | ❌ | ❌ | ❌ |
| Delete product | — | ❌ | ❌ | ❌ |

² Blocked while the product appears on an open PO (SUBMITTED, APPROVED or PARTIALLY_RECEIVED).

### 3.4 Supplier Management
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View suppliers | `supplier.view` | ✅ | ✅ | ✅ |
| Create / edit supplier | `supplier.manage` | ✅ | ✅ | ❌ |
| Deactivate / reactivate supplier | `supplier.deactivate` | ◐ ³ | ◐ ³ | ❌ |
| Delete supplier | — | ❌ | ❌ | ❌ |

³ Blocked while the supplier has open POs.

### 3.5 Inventory Management
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View stock levels and movement history | `stock.view` | ✅ | ✅ | ✅ |
| Record stock issue | `stock.issue` | ✅ | ✅ | ✅ |
| Record stock adjustment (in / out) | `stock.adjust` | ✅ | ✅ | ✅ |
| Edit or delete a stock movement | — | ❌ | ❌ | ❌ |
| Run stock integrity check | management command only | developer | — | — |

### 3.6 Purchase Management
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View purchase orders | `purchase.view` | ✅ | ✅ | ✅ |
| Create draft PO | `purchase.create` | ✅ | ✅ | ✅ |
| Edit / delete a DRAFT PO | `purchase.edit_draft` | ✅ | ✅ | ◐ ⁴ |
| Submit PO for approval | `purchase.submit` | ✅ | ✅ | ◐ ⁴ |
| Approve / reject PO (rejected POs can be reopened by their creator) | `purchase.approve` | ✅ | ◐ ⁵ | ❌ |
| Receive goods against PO | `purchase.receive` | ✅ | ✅ | ✅ |
| Close a partially received PO ("short close") | `purchase.close` | ✅ | ✅ | ❌ |
| Cancel PO | `purchase.cancel` | ✅ | ✅ | ❌ |

⁴ Staff can only edit, delete or submit **their own** draft POs.
⁵ **Separation of duties:** a Manager cannot approve or reject a PO they created themselves. Administrators have full access and are exempt (decision D6, as requested by the project owner).

### 3.6a Store Requisitions (added in step 6)
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| View requisitions and store issues | `requisition.view` | ✅ | ✅ | ✅ |
| Create a requisition | `requisition.create` | ✅ | ✅ | ✅ |
| Edit / delete / submit a draft | `requisition.edit_draft`, `requisition.submit` | ✅ | ✅ | ◐ ⁴ |
| Approve / reject | `requisition.approve` | ✅ | ◐ ⁷ | ❌ |
| Issue items from the store | `requisition.issue` | ✅ | ◐ ⁷ | ◐ ⁷ |
| Cancel (nothing issued yet) | `requisition.cancel` | ✅ | ✅ | ◐ ⁴ |
| Close a partly issued requisition | `requisition.close` | ✅ | ✅ | ❌ |

⁷ Nobody approves or issues a requisition they requested themselves; Administrators are exempt.

### 3.7 Reports & Activity Logs
| Action | Code | ADMIN | MANAGER | STAFF |
|---|---|:-:|:-:|:-:|
| Low-stock report | `report.low_stock` | ✅ | ✅ | ✅ |
| Stock movement report | `report.movements` | ✅ | ✅ | ✅ |
| Stock valuation report | `report.valuation` | ✅ | ✅ | ❌ |
| Purchase summary report | `report.purchases` | ✅ | ✅ | ❌ |
| Export a report to CSV | `report.export` | ✅ | ✅ | ◐ ⁶ |
| View activity log — business events | `audit.view_business` | ✅ | ✅ | ❌ |
| View activity log — security events (logins, password resets, role changes, user accounts, HR records) | `audit.view_security` | ✅ | ❌ | ❌ |

⁶ Only for reports the user is allowed to view.

### 3.8 API
API permissions are **identical** to the web permissions above for the same action: each endpoint names the action code it needs, and the services check ownership and self-approval rules again (Phase 3, [API guide](12-api-guide.md)). Money fields are removed for roles without `finance.view`. Anonymous requests get 401; HR Officers and General Employees get 403 on every business endpoint. The API has no user-management, HR or report endpoints in v1.

### 3.9 Django admin site (`/admin/`)
Only for the developer's `is_superuser` account, used for debugging. It is **not** part of the role model, ledger and log tables are read-only there, and it can be switched off in the demo settings.

---

### 3.10 HR records and roles (Phase 2)
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| Employee directory (working employees, work contacts only) | `employee.view_directory` | ✅ | ✅ | ✅ | ✅ | ✅ |
| View employee records, departments, designations | `employee.view` | ✅ | ❌ | ❌ | ✅ | ❌ |
| Create / edit employee records, change employment status | `employee.manage` | ✅ | ❌ | ❌ | ✅ | ❌ |
| Create / edit / deactivate departments and designations | `org.manage` | ✅ | ❌ | ❌ | ✅ | ❌ |
| Create login accounts, change roles, reset passwords | `user.*` | ✅ | ❌ | ❌ | ❌ | ❌ |
| View the roles & permission matrix | `role.view` | ✅ | ❌ | ❌ | ❌ | ❌ |
| View own profile, change own password, dashboard | `account.self`, `dashboard.view` | ✅ | ✅ | ✅ | ✅ | ✅ |
| Raise, edit, submit, cancel **own** store requisitions | `requisition.create/edit_draft/submit/cancel` | ✅ | ✅ | ✅ | ◐ ⁸ | ◐ ⁸ |
| See requisitions | `requisition.view` | ✅ | ✅ | ✅ | ◐ ⁸ | ◐ ⁸ |
| See every requisition and the store issues | `requisition.view_all` | ✅ | ✅ | ✅ | ❌ | ❌ |

⁸ Only their own requisitions: the list is filtered and opening someone else's requisition returns 403 (object rule `_own_unless_view_all`).

**Rules on top of the roles:** people who resign or are terminated have their login deactivated in the same transaction, and it cannot be reactivated (BR-23); the last active Administrator cannot be marked as having left; nobody marks themselves as having left; departments with working employees or active sub-departments, and designations held by working employees, cannot be deactivated (BR-24).

**Roles are defined in code** (`apps/accounts/permissions.py`), and the *Roles & permissions* page shows that exact map. The plan (D13) proposed storing roles in database tables; this is deferred until roles must be *edited* in the UI, because seeded permission rows would be wiped by the transactional tests (concurrency and migration tests) and the read-only page already shows the full matrix.

---

### 3.11 Week 1: masters, warehouses, stock documents
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| View item groups, banks, terms & conditions | `master.view` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Create / edit / deactivate them | `master.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| View and manage sales people | `sales_person.view`, `sales_person.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| View warehouses | `warehouse.view` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Create / edit / deactivate warehouses | `warehouse.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Approval policies | `approval_policy.manage` | ✅ | ❌ | ❌ | ❌ | ❌ |
| Stock transfers and putaway | `stock.transfer` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Report damaged / expired stock | `stock.damage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Approve / reject a transfer or damage report | approval policy | ✅ | ◐ ⁹ | ◐ ⁹ | ❌ | ❌ |

⁹ The role named in the approval policy (by default a Manager), never for their own document; Administrators always (D6).

### 3.12 Week 2: accounting
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| View accounting (chart, vouchers, journal, ledger, trial balance) | `accounting.view` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Chart of accounts, voucher and bank account types | `accounting.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Create / delete own draft vouchers | `voucher.create` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Post a voucher | `voucher.post` | ◐ ¹⁰ | ◐ ¹⁰ | ❌ | ❌ | ❌ |
| Reverse a posted manual voucher | `voucher.reverse` | ✅ | ✅ | ❌ | ❌ | ❌ |

¹⁰ Never a voucher they created themselves — no Administrator exemption (maker–checker, D15). The separate Accounts Officer / Accounts Manager roles of the plan (§7.2) are not created yet; Administrators and Managers hold these rights.

### 3.13 Week 2: procurement documents
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| Raise, submit, cancel own purchase requisitions | `purchase.requisition` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Approve / reject a requisition; choose the supplier on a comparative statement | `purchase.approve` | ✅ | ◐ ¹¹ | ❌ | ❌ | ❌ |
| Open a comparative statement, add quotations | `purchase.create` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Enter purchase invoices | `purchase.invoice` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Pay suppliers | `supplier.payment` | ✅ | ✅ | ❌ | ❌ | ❌ |

¹¹ Not their own requisition, nor a statement they prepared (Administrators exempt, D6). Invoices and payments post vouchers automatically from their document; the maker–checker rule of D15 applies to manual vouchers.

### 3.14 Week 2: sales
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| Open Sales; see orders, bookings, deliveries, customers, prices | `sales.view`, `customer.view` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Customers and the price chart (create, edit, deactivate) | `customer.manage`, `sales.price` | ✅ | ✅ | ❌ | ❌ | ❌ |
| DOC bookings; feed and DOC orders (create, submit, cancel own) | `sales.booking`, `sales.order` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Booking distribution | `sales.distribute` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Approve / reject a sales order (within the credit limit) | `sales.approve` | ✅ | ◐ ¹² | ❌ | ❌ | ❌ |
| Dispatch (delivery orders) | `sales.deliver` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Sales invoices, money receipts | `sales.invoice`, `sales.receipt` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Sales report | `report.sales` | ✅ | ✅ | ❌ | ❌ | ❌ |

¹² Never their own order (Administrators exempt, D6). `sales.view` changed from Managers-only to the three operational roles, because store staff take orders and dispatch.

### 3.15 Week 3: transportation, distribution, IT support, reports
| Action | Code | ADMIN | MANAGER | STAFF | HR_OFFICER | EMPLOYEE |
|---|---|:-:|:-:|:-:|:-:|:-:|
| See vehicles, crew, schedule, expiring papers | `transport.view` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Vehicles, vehicle types, crew, schedule; Vehicle Distribution | `transport.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Transport expenses, rent, trip bills | `transport.expense` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Plan, dispatch, complete and cancel trips | `distribution.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| Distribution report / Transport cost report | `report.distribution`, `report.transport` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Profit & loss, balance sheet | `accounting.view` | ✅ | ✅ | ❌ | ❌ | ❌ |
| Raise IT tickets, see own tickets | `support.view` | ✅ | ✅ | ✅ | ✅ | ✅ |
| Ticket desk: all tickets, assign, resolve | `support.manage` | ✅ | ❌ | ❌ | ❌ | ❌ |

Another person's ticket answers 404 for everyone except IT, so a ticket's existence is not revealed (tested for every role).

## 4. Testing the matrix

The matrix above is turned into a **data-driven test table** — (role, URL, HTTP method, expected status) — and a single parametrized pytest test runs every row for:
- an anonymous user (expect redirect to login / 401),
- each of the five roles (every row also covers the two Phase 2 roles; anything not granted to them must return 403, or 405 on POST-only URLs),
- a deactivated user (expect to be logged out / 401).

This gives full coverage of the matrix: whenever a permission changes, the test table changes with it, and any endpoint missing from the table makes the test fail. See doc 07.
