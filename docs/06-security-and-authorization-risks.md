# 06 — Security & Authorization Risk Assessment

**Status:** Draft for review.
**Scale:** Likelihood (L) and Impact (I) are rated 1–3; Risk = L × I. A risk of **6 or more** is high priority and must have an automated test.

---

## 1. Risk register

| ID | Risk | OWASP 2021 | L | I | Risk | Mitigation | Verified by |
|---|---|---|:-:|:-:|:-:|---|---|
| SEC-01 | **Broken access control on URLs** — a STAFF user opens a manager-only URL directly (for example `/purchases/7/approve/`) or calls the API. | A01 | 3 | 3 | **9** | `@require_permission` on every view, a DRF permission class on every API view, and the same check again inside services. Default deny: a view without a permission check fails the test suite. | Parametrized permission-matrix tests over **every** URL pattern (a test lists all URLs and fails if one is missing from the matrix). |
| SEC-02 | **Object-level checks (IDOR)** — STAFF edits or submits another person's draft PO by changing the ID. | A01 | 3 | 2 | **6** | Object checks inside `can(user, action, obj)` (ownership, state). | Tests: user A tries to act on user B's draft → 403. |
| SEC-03 | **Privilege escalation through extra form fields** — a user adds `role=ADMIN` or `quantity_on_hand=999` to a POST (mass assignment). | A01/A04 | 2 | 3 | **6** | Forms and serializers list their allowed fields explicitly (never `__all__`); `role` only on the admin's user form; `quantity_on_hand` read-only everywhere. | Tests that post extra fields and check they are ignored. |
| SEC-04 | **Breaking the approval rule** — a manager approves their own PO, or the last admin locks everyone out. | A04 | 2 | 3 | **6** | BR-13, BR-19 in services. | Unit + integration tests. |
| SEC-05 | **Brute-force / guessing passwords.** | A07 | 2 | 3 | **6** | Lock after 5 failures (FR-AUTH-03); Django password rules (minimum 10 characters, not common, not entirely numeric). | Tests EC-25, EC-26. |
| SEC-06 | **Finding valid usernames** through different error messages or response times. | A07 | 2 | 1 | 2 | One generic error message; run the password hasher even for unknown usernames. | Test that compares the messages. |
| SEC-07 | **Session weaknesses** — stolen or never-ending sessions. | A07 | 2 | 2 | 4 | `HttpOnly` cookies, `SameSite=Lax`, 30-minute idle timeout, new session ID at login (Django default), `Secure` flag in HTTPS settings. | Settings test + `check --deploy`. |
| SEC-08 | **CSRF** — a malicious page makes a logged-in user's browser submit a form. | A01 | 2 | 3 | **6** | Django `CsrfViewMiddleware`; every change uses POST; the API uses tokens, and if session authentication is used for the API, DRF still enforces CSRF. | Test: POST without a CSRF token → 403 (using `Client(enforce_csrf_checks=True)`). |
| SEC-09 | **Cross-site scripting (XSS)** through product, supplier or note fields. | A03 | 2 | 3 | **6** | Django auto-escaping; **no** `|safe` / `mark_safe` on user data; JavaScript uses `textContent`, never `innerHTML` with user data; Content-Security-Policy header if time allows. | Tests + Playwright: save `<script>` / `<img onerror>` in a name, check that nothing runs. |
| SEC-10 | **SQL injection** through search or filter inputs. | A03 | 1 | 3 | 3 | ORM only; no raw SQL; sort fields come from an allow-list. | Tests with `' OR 1=1 --`, `%`, `_`; sort parameter tampering. |
| SEC-11 | **Open redirect** through `?next=`. | A01 | 2 | 1 | 2 | Use Django `LoginView` (checks the redirect with `url_has_allowed_host_and_scheme`). | EC-27 test. |
| SEC-12 | **CSV / formula injection** — a product name like `=HYPERLINK(...)` runs as a formula when the export is opened in Excel. | A03 | 2 | 2 | 4 | Add `'` in front of cells that start with `=`, `+`, `-`, `@`, tab, or carriage return. | Unit test of the CSV helper. |
| SEC-13 | **Secrets or debug pages leaking** — `SECRET_KEY` in Git, `DEBUG=True` showing stack traces. | A05 | 2 | 3 | **6** | Read secrets from environment variables / `.env` (listed in `.gitignore`); `.env.example` has only placeholders; demo uses `DEBUG=False`. | `check --deploy`; a pre-commit/grep check for secrets. |
| SEC-14 | **Audit log tampering or gaps** — someone hides what they did. | A09 | 1 | 3 | 3 | Append-only model (`save()` refuses updates, `delete()` raises an error); no edit/delete views; Django admin read-only. | Tests that updates/deletes raise errors; tests that each service writes the expected log entry. |
| SEC-15 | **Sensitive data in logs** — passwords or tokens in ActivityLog `changes` or the error log. | A09 | 2 | 2 | 4 | `changes` built from a per-model list of allowed fields; password fields never included. | Test: after a password change, the log entry has no hash or password. |
| SEC-16 | **Django admin as a back door** — `/admin/` lets someone bypass business rules (for example editing `quantity_on_hand`). | A01/A05 | 2 | 3 | **6** | Only superusers can use it; business models are registered read-only or not registered; can be turned off by a setting. | Test: Manager/Staff cannot reach `/admin/`; the admin form has no on-hand field. |
| SEC-17 | **Race conditions that break business rules** (negative stock, receiving twice). | A04 | 2 | 3 | **6** | `transaction.atomic` + `select_for_update` + database CHECK constraints. | Concurrency tests (EC-01, EC-03) using `TransactionTestCase` and threads on PostgreSQL. |
| SEC-18 | **API token leakage / no expiry.** | A07 | 1 | 2 | 2 | Tokens only over the local demo; a user's token is deleted when they are deactivated or their password is reset; Postman environment files contain only placeholders. | Test: a deactivated user's token → 401. |
| SEC-19 | **Vulnerable dependencies.** | A06 | 1 | 2 | 2 | Pinned, supported versions; run `pip-audit` (as a one-off tool, not a project dependency) in week 6. | Report attached to the test summary. |
| SEC-20 | **Clickjacking.** | A05 | 1 | 2 | 2 | `X-Frame-Options: DENY` (Django default middleware). | Header test. |

---

### 1.1 Accepted risk — relaxed password policy (2026-11-11)
At the project owner's request, password strength rules were relaxed for development and the demo: minimum 8 characters only, one default password (set in `.env`), no forced change at first login. This raises **SEC-05** (password guessing) from risk 6 to **9** while the setting is active. It stays acceptable only because the system runs locally with fictional data and the 5-attempt lockout is still on. **Before any real use:** `PASSWORD_MIN_LENGTH=10`, restore the common-password and numeric-only validators, set `FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN=True`, and stop using the default password.

## 2. Authorization design checklist (applied to every new view)

- [ ] Does the view require login?
- [ ] Is there a `require_permission` (or DRF permission class) for the right action code?
- [ ] Does the service check the object's state and ownership again?
- [ ] Is the view POST-only if it changes anything?
- [ ] Does the form/serializer list its fields explicitly?
- [ ] Is the view added to the permission-matrix test table?
- [ ] Is an activity log entry written for any change?

## 3. Security testing activities
1. Automated: permission matrix, CSRF, XSS, injection, mass assignment, concurrency (pytest).
2. API: Postman negative tests (no token, wrong role, tampered IDs, invalid state changes).
3. Configuration: `python manage.py check --deploy --settings=config.settings.demo`.
4. Manual exploratory session focused on access control (doc 07 §6, charter EXP-03).
5. Dependency scan with `pip-audit` (week 6).

Out of scope: penetration testing of infrastructure, DoS/load testing, scanning third-party systems.
