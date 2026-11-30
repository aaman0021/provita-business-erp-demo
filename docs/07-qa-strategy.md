# 07 — Initial QA & Test Strategy

> **Results (2026-11-21):** see [qa/test-summary-report.md](qa/test-summary-report.md), [qa/traceability-matrix.md](qa/traceability-matrix.md), [qa/defect-log.md](qa/defect-log.md) and [test-results/](test-results/README.md).

**Status:** Draft for review. This document will grow into the full Test Plan (based on the IEEE 829 / ISO/IEC/IEEE 29119-3 structure) during week 1.

---

## 1. Objectives

1. Show that every **Must** requirement (doc 05) works, with traceable evidence.
2. Show that the **permission matrix** (doc 03) is enforced on the server for every endpoint.
3. Show that **inventory data stays correct** (invariants INV-1…INV-6) under normal use, edge cases and concurrent use.
4. Find and fix defects early: tests are written **alongside each module** (in the same week), not at the end.
5. Produce QA evidence for the defence: test plan, test cases, coverage report, defect log, test summary report and traceability matrix.

## 2. Test levels and tools

```
                ▲   few, slow, high confidence
               / \      E2E (Playwright)        ~15–20 scenarios
              /   \     API (Postman + DRF)     ~60–80 requests/assertions
             /     \    Integration (Django test client, pytest)
            /       \   Unit (services, permissions, models, helpers)
           ‾‾‾‾‾‾‾‾‾‾‾  many, fast
```

| Level | What is tested | Tool | Database |
|---|---|---|---|
| **Unit** | Service functions, permission rules (`can()`), model validation and constraints, helpers (CSV, PO numbering) | pytest + pytest-django | PostgreSQL test DB |
| **Integration** | Views: status codes, redirects, templates, messages, form errors; the permission matrix; activity log entries | Django test client via pytest | PostgreSQL test DB |
| **Concurrency** | Parallel issue/receive/approve (EC-01, EC-03) | pytest `transaction=True` + threads | PostgreSQL (needed — SQLite cannot do this) |
| **API (automated)** | Serializers, status codes, error format, auth, permissions | DRF `APIClient` in pytest | PostgreSQL test DB |
| **API (Postman)** | Black-box API checks; demonstrable in the defence | Postman collection with test scripts; Collection Runner (Newman optional) | Dev/demo DB with seed data |
| **End-to-end (UI)** | Critical user journeys in a real browser | Playwright (`pytest-playwright`) with Django's `live_server` | Temporary test DB |
| **Exploratory** | Time-boxed sessions guided by charters | Manual, with session notes | Dev DB |
| **Non-functional** | Query counts, response time with large data, accessibility, `check --deploy` | pytest, browser DevTools/Lighthouse | Dev DB |

## 3. Test design techniques (with where they are used)

| Technique | Applied to |
|---|---|
| **Equivalence partitioning** | Roles (anonymous / STAFF / MANAGER / ADMIN / inactive), product status (active/inactive), PO states |
| **Boundary value analysis** | Quantities (0, 1, 1,000,000, 1,000,001), prices (−0.01, 0, max), text lengths, reorder level vs on hand (low-stock limit) |
| **State transition testing** | PO lifecycle: **every valid transition** and **every invalid transition** (7 states × 7 actions table) |
| **Decision tables** | Permission matrix (role × action × object state × ownership) |
| **Negative / error testing** | Invalid input, tampered IDs, wrong state, extra fields, missing CSRF token |
| **Error guessing** | Double submission, browser back button after POST, Unicode text, very long input |
| **Use-case / scenario testing** | E2E journeys based on the workflows WF-1…WF-7 |
| **Risk-based prioritisation** | High security risks (≥ 6, doc 06) and Must requirements are tested first and most thoroughly |

## 4. Test strategy for each module

### M1 — Authentication & User Management
- **Unit:** `can()` for each action/role; last-admin protection; lockout counter and expiry; `must_change_password` middleware.
- **Integration:** login success/failure; inactive user; lockout after 5 tries, then unlock after 15 minutes (simulated with a frozen clock — `unittest.mock` on `timezone.now`); `?next=` handling; self-demotion blocked; role change takes effect on the next request; session cookie flags.
- **Security:** posting `role` on the profile form is ignored; username enumeration (same message); CSRF enforced on login.
- **E2E:** admin creates a user → user logs in → is forced to change password → sees the correct menu for their role.
- **Postman:** get token (valid/invalid); deactivated user's token gives 401.

### M2 — Dashboard
- **Unit:** each count/summary query against known fixture data (including the BR-17 low/out-of-stock limits).
- **Integration:** empty database (EC-21); STAFF does **not** get stock value in the response HTML; query count stays within a fixed limit.
- **E2E:** after a stock issue, the low-stock count changes; links open correctly filtered lists.

### M3 — Product Management
- **Unit:** SKU normalisation and case-insensitive uniqueness; price validation; deactivation blocked by open POs.
- **Integration:** CRUD by role; search with special characters; filters + pagination; XSS payload shown escaped; `quantity_on_hand` cannot be set by POST.
- **E2E:** create product → appears in the list → search finds it → deactivate → hidden from the PO product picker.
- **Postman:** list/search/paginate; create (valid, duplicate SKU, negative price); PATCH by STAFF → 403; DELETE → 405.

### M4 — Supplier Management
- **Unit:** code/name uniqueness; email/phone validation; deactivation blocked by open POs.
- **Integration:** CRUD by role; inactive supplier not offered on the PO form; detail page lists POs.
- **Postman:** create/update/validation errors; role checks.

### M5 — Inventory Management *(highest data-integrity risk)*
- **Unit:** `issue_stock`, `adjust_stock`: correct sign, `balance_after`, updated on-hand quantity, activity log written; insufficient stock; inactive-product rules (BR-08); reason/note rules; the movement model refuses update/delete.
- **Invariant tests:** after random sequences of operations (a simple loop over random valid and invalid actions), INV-1, INV-2 and INV-5 still hold.
- **Concurrency:** two threads issue the last units at the same time → exactly one succeeds; on hand never goes below 0 (EC-01).
- **Database constraint tests:** writing a negative on-hand value directly with `.update()` raises `IntegrityError`.
- **Integration:** forms by role; validation messages; history filters.
- **E2E:** issue stock → movement appears in history with the correct balance → dashboard updated.
- **Postman:** POST movement (valid, over-issue → 400, inactive product → 400); GET history with filters.

### M6 — Purchase Management *(most complex business logic)*
- **Unit:** a **state-transition table test** covering every (state, action) pair → expected new state or error; separation of duties (BR-13); submit checks (EC-13, EC-17); receive: partial, full, over-receipt, all-zero, rollback of the whole receipt (EC-15); cancel vs short-close rules; PO numbering; calculated totals.
- **Concurrency:** two approvals at once (EC-03); receive vs cancel race (EC-04).
- **Integration:** each action by each role and state; staff editing someone else's draft → 403; editing after submit → error (EC-18).
- **E2E (main demo journey):** STAFF creates PO → submits → MANAGER approves → STAFF receives part → receives the rest → stock levels and PO status are correct → activity log shows the whole chain.
- **Postman:** a full lifecycle folder that chains requests using environment variables, plus a negative folder (wrong state = 409, wrong role = 403, self-approval = 403/409).

### M7 — Reports & Activity Logs
- **Unit:** valuation sums (Decimal precision); date-range filters including the boundary days and time zones; CSV helper (escaping, formula injection, empty result).
- **Integration:** report access by role; CSV content-type and filename; export writes an `EXPORT` log entry; the log viewer hides security events from Managers.
- **Audit coverage test:** for each service action, assert that exactly one log entry with the expected action/entity is written.
- **E2E:** filter a report → export CSV → check the downloaded file's header and number of rows.

### Cross-cutting — Permission matrix suite
A single table `PERMISSION_CASES = [(url_name, kwargs, method, {role: expected_status})]` is created from doc 03 and run for anonymous, each role and an inactive user. A **"no URL left untested"** test reads Django's URL resolver and fails if any URL pattern is missing from the table.

## 5. Test data
- **Automated tests:** small builder functions (`make_product(...)`, `make_po(...)`) in `tests/factories.py` — every test creates its own data, and tests never depend on each other.
- **Postman / exploratory / demo:** the `seed_demo` command (fictional data, run only with approval).
- **Large-data performance check:** a generator option (`seed_demo --scale large`) creates 5,000 products and 50,000 movements, run only on a separate database.
- **No real company data at any time.**

## 6. Exploratory testing charters (week 6, 45–60 minutes each)
| ID | Charter |
|---|---|
| EXP-01 | Explore stock movements with unusual sequences and inputs to find ways stock and history could disagree. |
| EXP-02 | Explore the PO lifecycle using back button, multiple tabs and repeated submissions to find state inconsistencies. |
| EXP-03 | Explore every page as STAFF and try to reach manager/admin features through URLs, hidden fields and the API. |
| EXP-04 | Explore forms with odd input (Unicode, very long text, pasted spreadsheet data) to find validation and display problems. |
| EXP-05 | Explore reports and exports with edge-case date ranges and empty data. |

## 7. Defect management
- Defects are tracked in `docs/qa/defect-log.md` (or GitHub Issues if a remote repository is used) with: ID, title, steps to reproduce, expected vs actual, severity, priority, module, status, linked test case, and the commit that fixed it.
- **Severity:** S1 Critical (data corruption, security bypass, crash on a main workflow) · S2 Major (feature broken, workaround exists) · S3 Minor (cosmetic or validation-message issues) · S4 Trivial.
- Every fixed defect gets a **regression test** that failed before the fix.

## 8. Entry / exit criteria
**Entry (for each module):** requirements for the module approved; models reviewed; test cases drafted.
**Exit (for the defence release):**
- 100 % of Must requirements have at least one passing test (traceability matrix).
- 0 open S1 and 0 open S2 defects.
- Permission matrix suite and all invariant/concurrency tests pass.
- Coverage ≥ 90 % on services and permissions, ≥ 80 % overall.
- All Playwright E2E scenarios pass on Chromium and Firefox.
- The Postman collection runs with no failing assertions against the demo database.

## 9. Regression and smoke suites
- **Smoke (< 1 min):** login per role, dashboard loads, one action per module. Marked with `@pytest.mark.smoke`.
- **Full regression:** `pytest` (all unit, integration and API tests) + `pytest tests/e2e` before each weekly milestone and before the defence.
- **Optional CI:** a GitHub Actions workflow with a PostgreSQL service that runs lint + pytest on every push (only if a GitHub remote is used — decision D9).

## 10. QA documents that will be produced
| Document | Week |
|---|---|
| Test Plan (expanded from this strategy) | 1 |
| Test case specifications per module (`docs/qa/test-cases/*.md`, IDs like `TC-INV-012`) | 2–5, as each module is built |
| Postman collection + environment (`tests/api/`) | 5 |
| Defect log | 2–6 |
| Exploratory session notes | 6 |
| Requirements traceability matrix | 6 |
| Test Summary Report (results, coverage, defects found/fixed, risks remaining) | 6 |
