# 05 — Functional & Non-Functional Requirements

**Status:** Draft for review.
**Priority:** **M** = Must (needed for the defence), **S** = Should (planned; dropped only if the schedule slips), **C** = Could (stretch goal).
Every requirement ID is used in the traceability matrix (requirement → test cases) produced in week 6.

---

## 1. Functional requirements

### 1.1 Authentication & User Management (AUTH / USR)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-AUTH-01 | Users log in with a username and password, and log out. | M |
| FR-AUTH-02 | Inactive users cannot log in, and their open sessions stop working. | M |
| FR-AUTH-03 | After 5 failed logins in a row, the account is locked for 15 minutes. | M |
| FR-AUTH-04 | Sessions expire after 30 minutes of inactivity. | S |
| FR-AUTH-05 | Users can change their own password (current password required; minimum 8 characters — relaxed on owner request, see doc 06 §1.1). | M |
| FR-AUTH-06 | Users with a temporary password must change it before using the system. **Built but switched off** (`FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN=False`) on owner request. | S |
| FR-USR-01 | Admins can list, search and filter users by role and status. | M |
| FR-USR-02 | Admins can create users with a role and a temporary password. | M |
| FR-USR-03 | Admins can edit user details and change roles. | M |
| FR-USR-04 | Admins can deactivate/reactivate users, following BR-19. | M |
| FR-USR-05 | Admins can set a new password for a user; leaving it empty uses the configured default password. | S |

### 1.2 Dashboard (DASH)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-DASH-01 | Show counts of active, low-stock and out-of-stock products. | M |
| FR-DASH-02 | Show counts of POs waiting for approval and POs waiting to be received, with links to the filtered lists. | M |
| FR-DASH-03 | Show the 5 most recent stock movements and the top 5 low-stock products. | M |
| FR-DASH-04 | Show total stock value to Manager/Admin only. | S |
| FR-DASH-05 | Show a "my draft POs" / "rejected POs" notice to the person who created them. | C |

### 1.3 Product Management (PRD)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-PRD-01 | Manager/Admin can create, edit, deactivate and reactivate categories. | M |
| FR-PRD-02 | Manager/Admin can create products with the fields in doc 02 §3.3. | M |
| FR-PRD-03 | Manager/Admin can edit product details (but not the on-hand quantity). | M |
| FR-PRD-04 | Manager/Admin can deactivate/reactivate products, following BR-09. | M |
| FR-PRD-05 | All users can list products with search (SKU, name), filters (category, status, low stock), sorting and pagination (25 per page). | M |
| FR-PRD-06 | The product detail page shows current stock, stock status and the most recent movements. | M |
| FR-PRD-07 | A warning is shown when the selling price is lower than the cost price. | C |

### 1.4 Supplier Management (SUP)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-SUP-01 | Manager/Admin can create and edit suppliers. | M |
| FR-SUP-02 | Manager/Admin can deactivate/reactivate suppliers, following BR-09. | M |
| FR-SUP-03 | All users can list and search suppliers, with pagination. | M |
| FR-SUP-04 | The supplier detail page lists that supplier's POs. | S |

### 1.5 Inventory Management (INV)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-INV-01 | All users can view stock levels with status (OK / Low / Out), filters and pagination. | M |
| FR-INV-02 | All users can record a stock issue with a reason (BR-04, BR-06). | M |
| FR-INV-03 | All users can record a stock adjustment in or out with a reason (BR-04, BR-06, BR-08). | M |
| FR-INV-04 | All users can view movement history filtered by product, type, user and date range. | M |
| FR-INV-05 | Stock changes are atomic and safe when several users work at once (EC-01). | M |
| FR-INV-06 | A `check_stock_integrity` management command reports any product that breaks INV-1, INV-3 or INV-5. | S |

### 1.6 Purchase Management (PUR)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-PUR-01 | Users can create a draft PO with one or more lines. | M |
| FR-PUR-02 | Draft POs can be edited (header and lines) and deleted, according to the permission matrix. | M |
| FR-PUR-03 | Drafts can be submitted for approval (checks: EC-13, EC-17, BR-10). | M |
| FR-PUR-04 | Manager/Admin can approve or reject submitted POs, following BR-13; rejection needs a reason. | M |
| FR-PUR-05 | Users can record full or partial goods receipts against approved POs; stock updates automatically. | M |
| FR-PUR-06 | Manager/Admin can short-close partially received POs, with a reason. | S |
| FR-PUR-07 | Manager/Admin can cancel POs that have received nothing, with a reason. | M |
| FR-PUR-08 | The PO list can be filtered by status, supplier and date range; the PO detail page shows the lines, totals, status history and receipts. | M |

### 1.7 Reports & Activity Logs (RPT / AUD)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-RPT-01 | Low-stock report. | M |
| FR-RPT-02 | Stock movement report for a date range. | M |
| FR-RPT-03 | Stock valuation report (quantity × cost price, by category and grand total). Manager/Admin only. | M |
| FR-RPT-04 | Purchase summary report (by supplier and status, for a date range). Manager/Admin only. | S |
| FR-RPT-05 | CSV export of each report, with formula-injection protection (SEC-12). | S |
| FR-AUD-01 | The system records the activity log events listed in BR-20. | M |
| FR-AUD-02 | An activity log viewer with filters, limited by role as in doc 03 §3.7. | M |
| FR-AUD-03 | Activity log entries cannot be edited or deleted through any interface. | M |

### 1.8 API (API)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-API-01 | Token-based authentication for the API. | M |
| FR-API-02 | The endpoints listed in doc 01 §4, using the same services and permissions as the web UI. | M |
| FR-API-03 | Consistent JSON errors: `400` validation, `401` not logged in, `403` not allowed, `404` not found, `409` wrong state. | M |
| FR-API-04 | List endpoints are paginated. | M |
| FR-API-05 | A Postman collection + environment, with test scripts, is kept in the repository. | M |

### 1.9 Dashboard modules (MOD)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-MOD-01 | The dashboard shows a tile for each basic module the user's role may open: Administration, Masters, Inventory, Procurement, Reports. | M |
| FR-MOD-02 | Each module has a module page listing its menus; menus not built yet are marked "Coming soon". | M |

### 1.10 Demo data (DATA)
| ID | Requirement | Priority |
|---|---|:-:|
| FR-DATA-01 | A `seed_demo` management command creates **fictional** data (≈ 3 users per role, 8 categories, 60 products, 10 suppliers, 25 POs in different states, matching movements). It refuses to run unless `DEBUG` is on or a `--force` flag is given, and is only run with approval. | S |

---

## 2. Non-functional requirements

| ID | Category | Requirement | How it is checked |
|---|---|---|---|
| NFR-SEC-01 | Security | Every permission is enforced on the server for every web and API request. | Permission-matrix test suite (doc 07) |
| NFR-SEC-02 | Security | Protection against OWASP Top 10 risks that apply here (doc 06). | Security checklist + tests |
| NFR-SEC-03 | Security | Passwords hashed (Django default); no secrets in Git; `DEBUG=False` in demo settings. | Code review + `manage.py check --deploy` |
| NFR-REL-01 | Reliability / integrity | Multi-step changes (receipts, stock movements) are all-or-nothing; invariants INV-1…INV-6 always hold. | Unit + concurrency tests, integrity command |
| NFR-PERF-01 | Performance | List pages and reports respond in < 1 s locally with 5,000 products / 50,000 movements. | Timed test with generated data |
| NFR-PERF-02 | Performance | No N+1 query problems on list pages (fixed query count per page). | `django_assert_max_num_queries` tests |
| NFR-USE-01 | Usability | Responsive Bootstrap layout usable at 1366×768 and on a tablet (768 px). | Playwright at two viewport sizes |
| NFR-USE-02 | Usability | Every form shows clear field-level errors and keeps what the user typed after an error. | E2E + manual |
| NFR-USE-03 | Usability | Every successful action shows a confirmation message; destructive or final actions (cancel, close, deactivate) ask for confirmation. | Manual + E2E |
| NFR-ACC-01 | Accessibility | Form inputs have labels; keyboard navigation works; colour is never the only way to show status (badges also have text). | Manual checklist; Lighthouse accessibility score ≥ 90 on key pages |
| NFR-COMP-01 | Compatibility | Works in current Chrome, Edge and Firefox. | Playwright on Chromium and Firefox |
| NFR-MAINT-01 | Maintainability | Code passes `ruff`; business logic only in services; every service function has a docstring. | Lint + code review |
| NFR-TEST-01 | Testability | ≥ 90 % line coverage on `services.py` and `permissions.py`; ≥ 80 % overall. | `pytest --cov` report |
| NFR-AUD-01 | Auditability | Every state change can be traced to a user and a time. | Activity log tests |
| NFR-PORT-01 | Portability | A new machine (Windows) can be set up from the README in under 30 minutes. | Fresh-setup check in week 6 |
| NFR-PRIV-01 | Data privacy | Only fictional data is used; no real company, customer or employee data. | Review of the seed data |
| NFR-LOG-01 | Logging | Server errors are written to a log file without passwords, tokens or session IDs. | Code review + test |
