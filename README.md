# Provita Business ERP

Internship project (Software Development + Software Quality Assurance).
**Stack:** Python 3.13 · Django 5.2 LTS · PostgreSQL 17 · Bootstrap 5.3 · pytest · Playwright · Postman
All development, test and demo data is **fictional**.

📄 Documentation: [docs/](docs/README.md) — planning, design guide, [development log](docs/10-development-log.md), [user guide](docs/11-user-guide.md).

---

## Modules
| Module | What it does |
|---|---|
| **Administration** | Employee ID login with lockout, users and 5 roles, HR records, warehouses, approval policies, activity log |
| **Inventory** | Stock per warehouse, permanent stock ledger, adjustments, putaway, damage, transfers, store requisitions |
| **Master** | Item groups, categories and items, suppliers, sales people, banks, terms and conditions |
| **Accounting** | Chart of accounts, double-entry vouchers (maker–checker), automatic postings from stock and money events |
| **Procurement** | Requisitions, comparative statements, purchase orders, goods receipts, invoices (three-way match), payments |
| **Sales** | Customers with credit limits, price chart, day-old-chick bookings, orders, deliveries, invoices, receipts |
| **Distribution** | Delivery orders and trips |
| **Transportation** | Vehicles and papers, drivers and helpers, schedules, vehicle distribution, bills, expenses, rent |
| **Reports** | Inventory, master, accounts (trial balance, profit & loss, balance sheet), procurement, sales, distribution, transport; CSV |
| **IT Support** | Tickets and the ticket desk |

Also: REST API with token login ([guide](docs/12-api-guide.md)). Every permission is enforced on the server (default deny).
Quality evidence: [test summary](docs/qa/test-summary-report.md), [traceability](docs/qa/traceability-matrix.md),
[defect log](docs/qa/defect-log.md), [test results](docs/test-results/README.md).
Hosting and second-computer setup: [deployment guide](docs/13-deployment-guide.md).

Login IDs and passwords are not published. New employees get the default password from your own `.env` unless the admin types another one.
> ⚠️ The simple password policy is for local development and the demo only — see [docs/06 §1.1](docs/06-security-and-authorization-risks.md).

---

## Setup (Windows)
Requirements: [uv](https://docs.astral.sh/uv/), [Docker Desktop](https://www.docker.com/products/docker-desktop/), Git.

1. Install Python and the packages:
   ```bash
   uv python install 3.13
   ```
   ```bash
   uv venv --python 3.13 .venv
   ```
   ```bash
   uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
   ```
2. Copy `.env.example` to `.env`, set `DJANGO_SECRET_KEY` to a long random text and choose your own passwords.
3. Start PostgreSQL (Docker Desktop must be running):
   ```bash
   docker compose up -d db
   ```
4. Create the tables:
   ```bash
   .venv/Scripts/python.exe manage.py migrate
   ```
5. Create the first Administrator (choose your own Employee ID and password):
   ```bash
   DJANGO_SUPERUSER_PASSWORD=<your-password> .venv/Scripts/python.exe manage.py createsuperuser --noinput --employee_id <employee-id> --full_name "System Administrator"
   ```
6. (Optional) Load fictional demo data (employees, categories, suppliers, products, opening stock, purchase orders, requisitions):
   ```bash
   .venv/Scripts/python.exe manage.py seed_demo
   ```
7. Run the app and open http://127.0.0.1:8001:
   ```bash
   .venv/Scripts/python.exe manage.py runserver 127.0.0.1:8001
   ```

> On this machine use `127.0.0.1`, not `localhost` — `localhost` can resolve to IPv6 and hang. Port 8000 is used by another project, so the app runs on 8001.

## Tests
Run all automated tests:
```bash
.venv/Scripts/python.exe -m pytest -p no:playwright
```
With a coverage report:
```bash
.venv/Scripts/python.exe -m pytest -p no:playwright --cov --cov-report=term
```
Lint:
```bash
.venv/Scripts/ruff.exe check .
```

| Test location | What it covers |
|---|---|
| `apps/accounts/tests/` | Employee model, permissions, login and lockout, employee management |
| `apps/audit/tests/` | Activity log is append-only and never stores passwords |
| `apps/catalog/tests/`, `apps/suppliers/tests/` | Masters: models, database rules, screens, business rules |
| `apps/inventory/tests/` | Stock rules, permanent ledger, integrity check, **parallel-transaction tests**, screens |
| `apps/purchasing/tests/`, `apps/requisitions/tests/` | 72-case state-transition tables, approval/receiving/issuing rules, **parallel-transaction tests**, screens |
| `apps/core/tests/` | Dashboard modules, shared helpers, demo-data command |
| `tests/test_url_permissions.py` | The full permission matrix — fails if any URL has no access-control test |
| `tests/test_live_settings.py` | The hosted-site settings are strict (HTTPS, encrypted database, secrets from the environment) |
| `tests/e2e/` | 12 Playwright browser journeys |

## Project layout
```
config/            settings (base / dev / test / demo / live), URLs
apps/accounts/     Employee user model, roles, permissions.py, login, employee management
apps/audit/        Append-only ActivityLog and log_activity()
apps/catalog/      Categories and products
apps/suppliers/    Suppliers
apps/inventory/    Stock ledger, issue/adjust services, check_stock_integrity command
apps/purchasing/   Purchase orders, approvals, goods receipts (GRN)
apps/requisitions/ Store requisitions and store issues
apps/core/         Dashboard, module registry (modules.py), shared helpers, seed_demo command
templates/         Page templates (Bootstrap)
static/            Theme CSS, JS, logo and illustration, Bootstrap + icons (stored locally)
docs/              Planning, design, development log, user guide, QA documents
```
