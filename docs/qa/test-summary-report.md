# Test Summary Report — Provita Business ERP

**Release tested:** all ten modules of the owner's structure (commit `a7b7540` + the System QA changes in this commit).
**Period:** 2026-11-19 → 2026-11-21. **Environment:** Windows 11, Python 3.13, Django 5.2, PostgreSQL 17 (Docker),
Chromium (Playwright). **Data:** fictional only.
All numbers below come from executed runs; the raw reports are in [../test-results/](../test-results/).
*(Corrected 2026-11-23: the per-level counts in section 2 were first written as estimates; they now come from the JUnit report of the final run.)*

## 1. Summary

| Measure | Result |
|---|---|
| Automated tests (final full run) | **3,457 passed, 0 failed, 0 errors, 0 skipped** — 1 h 36 min |
| Browser end-to-end journeys | **12 / 12 passed** (included in the run above) |
| Line coverage, whole application | **93 %** (8,791 statements, 576 not run) |
| Coverage, service and permission modules | **91 % – 100 %** (lowest: IT support services 91 %) |
| Exploratory probes | **25 / 25** behaved as expected, demo data unchanged |
| Defects | **15 found, 15 closed, 0 open** (2 S1, 3 S2, 7 S3, 3 S4) |
| Business rules with a passing test | **47 / 47** |
| Functional requirements | 52 of 57 covered, 5 partly |

**Recommendation:** ready for the defence demonstration. Remaining gaps (section 5) are documented and none is a
Must-level functional gap except two partly covered API items.

## 2. Test levels and what was run

| Level | Tool | Tests | Result |
|---|---|---:|---|
| Unit + integration (services, models, views, forms) | pytest + pytest-django, PostgreSQL test DB | 832 | all passed |
| Permission matrix (every URL × anonymous + 5 roles) | `tests/test_url_permissions.py` | 2,431 | all passed |
| Architecture (layering of every source file) | `tests/test_architecture.py` | 149 (1 per file) | all passed |
| Concurrency (parallel issue / receive / approve) | pytest, transactional, threads | 5 | all passed |
| Data migrations forward and backward | pytest, transactional | 2 | all passed |
| API | DRF `APIClient` | 26 | all passed |
| End-to-end (real browser) | Playwright + Django `live_server` | 12 journeys | all passed |
| **Total (final run)** | | **3,457** | **all passed** |
| Exploratory | scripted probes in Chromium on the demo server | 25 probes | as expected |
| Static checks | `ruff`, `manage.py check --deploy` (demo settings) | — | ruff clean; 4 HTTPS warnings (section 6) |

### End-to-end journeys
| ID | Journey | Result |
|---|---|:-:|
| E2E-01 | Wrong password refused, case-insensitive Employee ID, login, logout | ✅ |
| E2E-02 | Store staff cannot reach Accounting or user management (403) | ✅ |
| E2E-03 | Purchase order → submit → another person approves → goods receipt; stock +40 | ✅ |
| E2E-04 | Feed order → credit check → approve → dispatch (stock −10) → invoice → payment (Paid) | ✅ |
| E2E-05 | Order over the credit limit: warning shown, approval refused | ✅ |
| E2E-06 | Voucher maker sees no *Post* button; a second person posts it | ✅ |
| E2E-07 | Trip: plan → Vehicle Distribution → dispatch → complete; delivery becomes *Delivered* | ✅ |
| E2E-08 | IT ticket: raise → assign → resolve → requester closes; another employee gets 404 | ✅ |
| E2E-09 | Report CSV export downloads with the expected content | ✅ |
| E2E-10 | `<script>` / `onerror` in a supplier name is shown as text, never executed | ✅ |
| E2E-11 | No sideways scrolling at 375 px on four main pages (found DEF-001) | ✅ |
| E2E-12 | POST without a CSRF token is refused (403) | ✅ |

## 3. Coverage

| Module (services / permissions) | Coverage | | Module | Coverage |
|---|---:|---|---|---:|
| accounting/services | 96 % | | purchasing/services | 98 % |
| accounts/permissions | 98 % | | requisitions/services | 95 % |
| accounts/services | 93 % | | sales/services | 92 % |
| api/permissions | 100 % | | suppliers/services | 100 % |
| audit/services | 100 % | | support/services | 91 % |
| catalog/services | 100 % | | transport/services | 92 % |
| distribution/services | 92 % | | **whole application** | **93 %** |
| inventory/services | 97 % | | | |

Exit criterion (doc 07 §8: ≥ 90 % on services and permissions, ≥ 80 % overall): **met**. Report:
`coverage-2026-11-19.xml`.

## 4. Defects
See [defect-log.md](defect-log.md). The two S1 defects were both data-integrity or security problems found by tests or a
data check before the owner saw them: the negative *Goods received not invoiced* balance (DEF-002) and API tokens that
survived a password reset (DEF-009). Four defects were in documentation or process, including two found in this QA
round: test results that a `.gitignore` rule kept out of the repository (DEF-013), and a development-log claim
that browser tests had run when none existed (DEF-014). Both were corrected openly.

## 5. Gaps and remaining risks

| Item | Why it matters | Status / mitigation |
|---|---|---|
| Firefox / Edge (NFR-COMP-01) | Browser compatibility | Chromium only; Firefox is not installed on the test machine (needs a download) |
| Large-data performance (NFR-PERF-01) | < 1 s with 5,000 products / 50,000 movements | Not measured; query-count tests prevent N+1 queries on every list |
| Tablet width 768 px (NFR-USE-01) | Layout | Phone (375 px) and desktop (1366 px) tested; tablet not measured separately |
| Accessibility audit (NFR-ACC-01) | Screen readers, keyboard | Labels and text badges checked; no Lighthouse or keyboard-only walkthrough |
| Postman collection (FR-API-05) | API demonstrability | Present in `docs/postman/`, not run in this cycle |
| API pagination assertion (FR-API-04) | List size limits | Pagination is used; no dedicated test |
| Fresh-machine setup (NFR-PORT-01) | Hand-over | Not tried on a second machine |
| Session expiry in a browser (FR-AUTH-04) | Security | Setting verified by test; 30 minutes not waited out |

## 6. Accepted risks
- `manage.py check --deploy` on the demo settings reports 4 warnings: HSTS, SSL redirect, secure session cookie and secure
  CSRF cookie are not enabled. They require HTTPS, which the local demo (plain HTTP on 127.0.0.1) does not use. A real
  deployment must enable them; production configuration is out of this project's scope.
- Simple passwords (minimum 8 characters, one default password) on the owner's request (doc 06 §1.1); passwords are still
  hashed, login lockout and server-side permissions apply.

## 7. Exit criteria (doc 07 §8)

| Criterion | Result |
|---|:-:|
| 100 % of Must requirements have a passing test | 🟡 all except FR-API-04 / FR-API-05 (partly) |
| 0 open S1 and S2 defects | ✅ |
| Permission matrix, invariant and concurrency tests pass | ✅ |
| Coverage ≥ 90 % services / permissions, ≥ 80 % overall | ✅ 91–100 % / 93 % |
| All E2E scenarios pass on Chromium and Firefox | 🟡 Chromium 12/12; Firefox not run |
| Postman collection runs without failing assertions | ⬜ not run |
