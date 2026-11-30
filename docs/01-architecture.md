# 01 — Project Architecture & Module Breakdown

**Project:** Business Operations & Inventory Management System (working name: *BizOps IMS*)
**Status:** Draft for review — no code written yet
**Data policy:** All data is fictional. No confidential Provita Group data is used.

---

## 1. Architectural style

A **single Django project (modular monolith)** with server-rendered pages and a small JSON API.

| Concern | Choice | Why |
|---|---|---|
| Application style | Modular monolith (one Django project, several apps) | Right size for one developer in 6 weeks. No microservices, no message queues, no SPA framework. |
| UI | Django templates + Bootstrap 5 + small amounts of vanilla JavaScript | Server-side rendering keeps permission checks in one place and pages easy to test. |
| API | Small REST API under `/api/v1/` (Django REST Framework — see decision D1) | Needed for Postman API testing; reuses the same business logic as the UI. |
| Database | PostgreSQL (used for development **and** tests) | Tests must exercise the real constraints, row locks and transaction behaviour. |
| Business logic | **Service layer** (`services.py` in each app) | One place for every business rule, used by both web views and API views. Easy to unit-test. |
| Authorization | **One central permission module** (`accounts/permissions.py`) | The permission matrix (doc 03) is defined once in code and checked on the server for every request. |
| Audit | Explicit `log_activity(...)` calls from services | Explicit calls are easier to test than Django signals and always know who the actor is. |

### 1.1 Request flow

```
Browser (HTML form)                 Postman / API client
        │                                   │
        ▼                                   ▼
 Django web view                      DRF API view
 (login_required + permission check)  (authentication + permission class)
        │                                   │
        └──────────────┬────────────────────┘
                       ▼
              Service layer (services.py)
       - validates business rules
       - runs inside transaction.atomic()
       - locks rows when changing stock (select_for_update)
       - writes the ActivityLog entry
                       │
                       ▼
               Django ORM models
                       │
                       ▼
                  PostgreSQL
     (unique, foreign-key and CHECK constraints as the last line of defence)
```

**Main rule:** views stay thin. A view reads input, checks permission, calls a service, and renders or redirects. Views never change stock or PO status directly.

### 1.2 Defence in depth for data integrity

Each business rule is enforced at the highest layer that makes sense, and the most important ones also at the database layer:

1. **Form / serializer validation** — gives the user a clear message (for example, "Quantity must be at least 1").
2. **Service layer** — business rules (for example, "you cannot receive more than was ordered", "stock cannot go below zero").
3. **Database constraints** — `CHECK (quantity_on_hand >= 0)`, unique SKU, `PROTECT` on foreign keys. These catch bugs and race conditions that slip through the layers above.

---

## 2. Technology stack and dependencies

The dependency list is kept short on purpose. Exact versions are pinned in week 1.

| Purpose | Package / tool | Notes |
|---|---|---|
| Language | Python 3.12 or 3.13 | |
| Web framework | Django 5.2 LTS | Long-term support release, supported until April 2028 |
| DB driver | `psycopg` (v3) | |
| API | `djangorestframework` | **Decision D1** — the only extra runtime dependency |
| Unit/integration tests | `pytest`, `pytest-django`, `pytest-cov` | Django's test runner is used underneath. See decision D7. |
| Browser automation | `pytest-playwright` (Playwright for Python) | Runs against Django's `live_server` |
| API testing | Postman (collection + environment files saved in the repo) | Newman CLI is optional |
| Linting/formatting | `ruff` | Dev-only |
| UI | Bootstrap 5.3 (files stored in `static/`, no CDN) | Works offline during the defence |
| Version control | Git | |

**Left out on purpose:** Celery/Redis, Docker (optional at most), React/Vue, PDF generation libraries, charting libraries (simple Bootstrap cards and tables instead; Chart.js only as a stretch goal), `django-axes` (a simple built-in login throttle instead), `factory_boy` (small test-data helper functions instead).

---

## 3. Proposed project layout

```
IUB InternShip Project/
├── docs/                      ← planning, test plan, test reports
├── manage.py
├── requirements.txt           ← runtime dependencies (pinned)
├── requirements-dev.txt       ← test and lint dependencies
├── pytest.ini / pyproject.toml
├── .env.example               ← example settings; the real .env is never committed
├── config/
│   ├── settings/
│   │   ├── base.py
│   │   ├── dev.py
│   │   ├── test.py
│   │   └── demo.py        ← DEBUG=False, used for the defence demo
│   ├── urls.py
│   └── wsgi.py
├── apps/
│   ├── accounts/      ← custom User, roles, login/logout, user management, permissions.py
│   ├── core/          ← dashboard, base templates, shared helpers (pagination, CSV)
│   ├── audit/         ← ActivityLog model and log_activity() helper
│   ├── catalog/       ← Category, Product
│   ├── suppliers/     ← Supplier
│   ├── inventory/     ← StockMovement, stock services (issue, adjust, receive hook)
│   ├── purchasing/    ← PurchaseOrder, lines, goods receipts, PO state machine
│   └── reports/       ← report pages, CSV exports, activity-log viewer
├── templates/
├── static/
└── tests/
    ├── e2e/           ← Playwright browser tests
    └── api/           ← Postman collection and environment files
```

Unit and integration tests live next to each app (`apps/<app>/tests/`). Browser (end-to-end) tests live in `tests/e2e/`.

Inside each app, the convention is:

```
models.py      services.py     forms.py      views.py     urls.py
serializers.py api.py          templates/    tests/
```

---

## 4. Module breakdown

### M1 — Authentication & User Management (`accounts`)
- Login, logout, change own password.
- Custom `User` model with a `role` field (Administrator / Manager / Inventory Staff). **Decision D2.**
- Administrator: create users, edit users, change roles, deactivate/reactivate users, set a temporary password.
- Simple login throttle: lock a username for 15 minutes after 5 failed attempts.
- Session idle timeout (30 minutes).
- `permissions.py`: the capability map and the `can(user, action, obj=None)` helper used by every module.

### M2 — Dashboard (`core`)
- Summary cards: active products, low-stock products, out-of-stock products, POs waiting for approval, POs waiting to be received, total stock value (Manager/Admin only).
- Short lists: 5 most recent stock movements, the most urgent low-stock items.
- Content depends on role: each user sees only what they may act on.

### M3 — Product Management (`catalog`)
- Categories: list, create, edit, deactivate.
- Products: list with search (SKU/name), filter (category, active, low stock), pagination; create, edit, deactivate/reactivate; detail page with current stock and movement history.
- SKU is unique and stored in upper case.

### M4 — Supplier Management (`suppliers`)
- List/search, create, edit, deactivate/reactivate.
- Supplier detail page shows that supplier's purchase orders.

### M5 — Inventory Management (`inventory`)
- Stock levels table (on hand, reorder level, status: OK / Low / Out).
- Record a **stock issue** (goods leaving the warehouse) with a required reason.
- Record a **stock adjustment** (in or out) with a required reason (count correction, damaged, expired, opening balance, other).
- Movement history (ledger) per product and overall, with filters.
- Stock changes are never edited or deleted — mistakes are corrected with an opposite adjustment.
- Management command `check_stock_integrity` confirms that each product's on-hand quantity equals the sum of its movements.

### M6 — Purchase Management (`purchasing`)
- Create a draft PO (supplier, expected date, lines with product, quantity and unit cost).
- Submit → Approve / Reject → Receive (partial or full) → Close short / Cancel.
- Each goods receipt creates stock movements inside the same database transaction.
- PO detail page shows the status timeline and the receipt history.

### M7 — Reports & Activity Logs (`reports`, `audit`)
- Reports (on screen and as CSV export): Low stock, Stock valuation, Stock movements (date range), Purchase summary (by supplier/status/date range).
- Activity log viewer with filters (user, action, entity type, date range). Read-only.

### Cross-cutting — REST API
A deliberately small API (decision D1), mainly so the project can be tested with Postman:

| Endpoint | Methods | Purpose |
|---|---|---|
| `/api/v1/auth/token/` | POST | Get an API token (DRF TokenAuthentication) |
| `/api/v1/products/` | GET, POST | List/search, create |
| `/api/v1/products/{id}/` | GET, PATCH | Detail, update (no DELETE) |
| `/api/v1/suppliers/` | GET, POST | |
| `/api/v1/suppliers/{id}/` | GET, PATCH | |
| `/api/v1/stock/` | GET | Stock levels |
| `/api/v1/stock/movements/` | GET, POST | History; POST records an issue or adjustment |
| `/api/v1/purchase-orders/` | GET, POST | |
| `/api/v1/purchase-orders/{id}/` | GET, PATCH | PATCH only while in DRAFT |
| `/api/v1/purchase-orders/{id}/{action}/` | POST | `submit`, `approve`, `reject`, `cancel`, `close`, `receive` |

User management and reports are **web-only** in the first version, which keeps the API smaller and the attack surface lower.

---

## 5. Environments

| Environment | Purpose | Database |
|---|---|---|
| Development (local, Windows) | Day-to-day development and manual testing | Local PostgreSQL, database `bizops_dev` |
| Test (automatic) | pytest and Playwright | Temporary `test_bizops_dev` database created and dropped by pytest-django |
| Demo (defence) | Live demonstration | Local PostgreSQL, database `bizops_demo`, filled with fictional seed data |

**Production deployment is out of scope.** Nothing will be deployed without explicit approval.

---

## 6. Approval checkpoints (as required by the project rules)

The following actions will **not** happen without the owner's explicit approval at the time:

1. Creating or running any database migration (the first one happens in week 1, once the custom User model is approved).
2. Any destructive database operation (dropping or flushing a database, deleting data in bulk, resetting migrations).
3. Running the fictional seed-data command against any database.
4. Any deployment outside the local machine.
5. Adding any dependency not listed in section 2.
