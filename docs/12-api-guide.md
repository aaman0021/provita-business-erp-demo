# 12 — REST API Guide (v1)

**Added:** Enterprise Upgrade Phase 3 (2026-11-15). **Code:** `apps/api/`. **Postman:** `docs/postman/`.

The API gives programs (and Postman) the same data and actions as the web screens. It calls **the same service functions**, so every business rule, permission check, row lock and activity-log entry is identical to the web. There is no separate "API logic" to get out of step.

---

## 1. Basics

| Item | Value |
|---|---|
| Base URL (local) | `http://127.0.0.1:8001/api/v1` |
| Format | JSON in and out (`Content-Type: application/json`) |
| Authentication | Token: `Authorization: Token <key>` (the browser session also works) |
| Pagination | `?page=2&page_size=50` (25 by default, at most 100); responses have `count`, `next`, `previous`, `results` |
| Dates | `YYYY-MM-DD`; times are ISO 8601 in Asia/Dhaka |
| Money | Strings with two decimals, e.g. `"125.50"` |

### Status codes
| Code | Meaning |
|---|---|
| 200 / 201 / 204 | OK / created / done, nothing to return |
| 400 | Invalid input or a business rule was broken; the body explains (`{"detail": "..."}` or one message per field) |
| 401 | No token, a wrong token, or the account is inactive |
| 403 | Your role may not do this (same rules as the web) |
| 404 | No such record |
| 405 | The method is not allowed, e.g. changing a stock movement |

## 2. Authentication

```http
POST /api/v1/auth/token/
{"employee_id": "<employee-id>", "password": "<password>"}

200 {"token": "9944b0…", "employee_id": "<employee-id>", "role": "STAFF"}
```

- It uses the web login form, so **the same lockout** applies (5 wrong passwords → locked for 15 minutes) and the same generic error message (`401`, it never reveals whether an Employee ID exists). Failed attempts are written to the activity log.
- Deactivated employees (including people who have left, BR-23) get no token, and their existing token stops working at once.
- `DELETE /api/v1/auth/logout/` deletes your token. A token is also deleted automatically when the account is deactivated or its password changes, whether the employee changes it or an Administrator resets it (SEC-18).
- `GET /api/v1/me/` returns your Employee ID, role and the list of permission codes you have.

## 3. Endpoints

| Method and path | Permission | Notes |
|---|---|---|
| `GET /products/` · `GET /products/{id}/` | `product.view` | Filters: `q` (SKU or name), `category` (id), `stock` (`OK`/`LOW`/`OUT`), `active=all` |
| `GET /suppliers/` · `GET /suppliers/{id}/` | `supplier.view` | Filters: `q`, `active=all` |
| `GET /stock/movements/` · `GET /stock/movements/{id}/` | `stock.view` | The ledger. Filters: `product`, `type`, `date_from`, `date_to`. Movements can never be changed (`PUT`/`DELETE` → 405) |
| `POST /stock/movements/issue/` | `stock.issue` | `{"product", "quantity", "reason", "note"}` |
| `POST /stock/movements/adjust/` | `stock.adjust` | `{"product", "direction": "IN"/"OUT", "quantity", "reason", "note"}` |
| `GET /purchase-orders/` · `GET /purchase-orders/{id}/` | `purchase.view` | With lines. Filters: `status`, `supplier` |
| `POST /purchase-orders/` | `purchase.create` | `{"supplier", "order_date", "expected_date", "notes", "lines": [{"product", "quantity", "unit_cost"}]}` → a DRAFT |
| `POST /purchase-orders/{id}/submit/` | `purchase.submit` | Staff: only their own drafts |
| `POST /purchase-orders/{id}/approve/` | `purchase.approve` | Nobody approves their own order (Administrators exempt, BR-13) |
| `POST /purchase-orders/{id}/reject/` | `purchase.approve` | `{"reason"}` required |
| `POST /purchase-orders/{id}/cancel/` · `close/` | `purchase.cancel` · `purchase.close` | `{"reason"}` required |
| `POST /purchase-orders/{id}/receive/` | `purchase.receive` | `{"received_date", "lines": [{"line", "quantity"}], "delivery_challan_no", "vehicle_no", "driver_name", "driver_phone", "remarks"}`. All lines or none; over-delivery refused |

**Money fields** (`cost_price`, `stock_value`, PO `unit_cost`, `line_total`, `total`) are left out for roles without `finance.view` (Inventory Staff), exactly as the web pages hide them.

**Not in v1:** user accounts, HR records and reports (use the web screens and the CSV export).

## 4. Postman

1. Import `docs/postman/Provita_ERP_API.postman_collection.json` and `docs/postman/Provita_ERP_local.postman_environment.json`.
2. Select the environment **Provita ERP — local** and type the demo password into its `password` variable. The file is shipped without it on purpose (SEC-18: no passwords in shared files). Load the demo data first (`python manage.py seed_demo`) and start the server on port 8001.
3. Run the collection with the **Collection Runner** (folders in order). 25 requests, 48 tests: tokens for three roles, money fields hidden from staff, stock adjustment and refused over-issue, the full purchase-order workflow (staff cannot approve, over-delivery refused, partial receipt), and security checks (no token → 401, HR Officer → 403, logout invalidates the token).
4. The wrong-password test uses a non-existent Employee ID, so running the collection many times never locks a real demo account.

Each run creates one demo purchase order and a goods receipt in the local database (fictional data).

## 5. How it is tested
- `apps/api/tests/test_api.py`: authentication, lockout, inactive users, permissions per role, hidden money fields, stock rules, the purchase-order workflow and its error cases.
- `tests/test_url_permissions.py`: every API URL × anonymous and all five roles (default deny).
- A live check that replays the Postman flow against the running server passed 29 of 29 checks on 2026-11-15. The Postman collection itself has not been run here, because Node.js/Newman is not installed on this PC.
