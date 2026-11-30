# 08 — Four-Week Implementation Roadmap

**Status:** Approved by the project owner on 2026-11-11 (time available reduced from 6 to 3–4 weeks).
**Approach:** each week ends with a working, tested increment. Tests are written in the same week as the feature. Week 4 is for system-level QA and defence preparation, and also acts as a buffer.

---

## Overview

| Week | Theme | Main deliverable | QA deliverable |
|---|---|---|---|
| 1 | Foundations, users & master data | Project skeleton, employee-ID login, roles, admin user management, activity log, categories, products, suppliers | pytest setup, auth/permission/user tests, product/supplier tests |
| 2 | Inventory & purchasing | Stock ledger, issue/adjust, stock levels, PO lifecycle with approval and receiving | Invariant, concurrency and state-transition tests |
| 3 | Dashboard, reports, API | Dashboard, reports + CSV, activity log viewer, small REST API | API tests (pytest) + Postman collection; **feature freeze at end of week** |
| 4 | System QA & defence prep | Bug fixes, demo data, README | Playwright E2E, exploratory testing, traceability matrix, test summary report |

---

## Week 1 — Foundations, Users & Master Data
**Increment 1a (first build):**
- Git repository, `.gitignore`, `.env.example`, pinned requirements.
- Django project with split settings (base/dev/test/demo); PostgreSQL in Docker.
- Custom `User` model: employees log in with their **Employee ID**; one role per employee.
- Login (with lockout after 5 failed attempts), logout, change password, forced password change for new accounts, 30-minute idle timeout.
- `permissions.py` (permission map + `can()` + decorator).
- `ActivityLog` + `log_activity()`.
- Admin: create employee accounts (assign Employee ID + role), edit, change role, deactivate/reactivate, reset password.
- Base layout (Bootstrap), role-based menu, 403/404 pages, placeholder dashboard.
- Tests for all of the above.

**Increment 1b:** categories, products, suppliers (CRUD, search, filter, pagination, deactivation) + tests.

## Week 2 — Inventory & Purchasing
- Stock movement ledger, issue and adjustment forms, stock levels, movement history, integrity check command.
- Purchase orders: draft → submit → approve/reject → receive (partial/full) → close/cancel.
- Tests: boundaries, invariants, concurrency (PostgreSQL), full PO state-transition table, separation of duties.

## Week 3 — Dashboard, Reports, Activity Log, API
- Dashboard summary cards and lists (role-specific).
- Reports: low stock, stock movements, stock valuation, purchase summary + CSV export.
- Activity log viewer with filters.
- Small DRF API (products, suppliers, stock, purchase orders) + Postman collection.
- **Feature freeze at the end of week 3.**

## Week 4 — System QA & Defence Preparation
- Playwright E2E (≈ 10–15 scenarios), exploratory sessions, bug fixes with regression tests.
- Security pass (`check --deploy`, `pip-audit`), traceability matrix, Test Summary Report.
- `seed_demo` command with fictional demo data, README, demo script and slides.

---

## Scope reductions compared with the 6-week plan
- Dropped: optional CI workflow, large-data performance run, FR-DASH-05, FR-PRD-07, Lighthouse audit.
- Reduced: E2E scenarios (15–20 → 10–15), exploratory sessions (5 → 3: EXP-01, EXP-02, EXP-03).

## What to cut next if behind (in order)
1. Purchase summary report (FR-RPT-04).
2. Short-close of POs (FR-PUR-06) — cancel remains.
3. API reduced to products + stock + PO read/approve/receive.

**Never cut:** server-side permissions, the stock ledger and its integrity, PO approval/receiving, and the core automated tests.
