# Test results

Real runs only — every number here comes from an executed `pytest` run on the development machine
(Windows 11, Python 3.13, PostgreSQL 17 in Docker). Nothing is estimated.

## 2026-11-19 — Week 2 full regression and week 3 tests

### Run 1: full regression of the committed week-2 code (commit `1cfbe00`)
Command: `pytest -q --junitxml=docs/test-results/full-regression-2026-11-19.xml` (all of `apps/` and `tests/`).

| Tests | Passed | Failed | Errors | Skipped | Time |
|---:|---:|---:|---:|---:|---:|
| 2,928 | 2,927 | 1 | 0 | 0 | 1 h 24 min |

Machine-readable report: [full-regression-2026-11-19.xml](full-regression-2026-11-19.xml).

**The one failure** — `tests/test_architecture.py::test_no_upward_or_circular_imports[reports/definitions.py]`:
*"reports/definitions.py imports unknown app layer transport"*.
Cause: week 3 was built **while** this run was going (owner's request). The layering test reads each source
file from disk when it runs, but its table of layers had been loaded when the run started. The week-3
version of `reports/definitions.py` (with its new `transport` import) was read against the old table.
It is not a defect of the committed code; the test passed in run 2 with the week-3 table.

### Run 2: week-3 code and everything it touches
Command: `pytest tests/test_architecture.py apps/transport apps/distribution apps/support apps/reports
apps/core/tests apps/accounting apps/sales tests/test_url_permissions.py -k "<week-3 URLs and the
non-matrix tests>"`.

| Tests | Passed | Failed | Time |
|---:|---:|---:|---:|
| 938 | 938 | 0 | 15 min |

Included: the layering check for every source file; transport (19), distribution (19), IT support (10) and
week-3 report (6) tests; the permission-matrix rows of every new URL for anonymous users and all five
roles (including "another person's IT ticket answers 404"); the accounting, sales, reports and core
suites, which week 3 changed (new system accounts, delivery confirmation, new reports, every menu built).

## 2026-11-19 → 21 — System QA: browser tests and the final full run

### Run 3: browser journeys while fixing (E2E-01 … E2E-12)
`pytest tests/e2e --browser chromium` — first runs found DEF-001 (Stock on hand wider than a 375 px screen); after the
fix **12 passed** (6 min). Report: [e2e-2026-11-19.xml](e2e-2026-11-19.xml). Screenshots: [e2e-screenshots/](e2e-screenshots/).

### Run 4: final full regression with coverage (all of `apps/` and `tests/`, browser tests included)
Command: `pytest --browser chromium --cov=apps --cov-report=term --cov-report=xml --junitxml=...`

| Tests | Passed | Failed | Errors | Skipped | Time | Coverage |
|---:|---:|---:|---:|---:|---:|---:|
| 3,457 | 3,457 | 0 | 0 | 0 | 1 h 36 min | 93 % |

Reports: [final-regression-2026-11-19.xml](final-regression-2026-11-19.xml),
[coverage-2026-11-19.xml](coverage-2026-11-19.xml). Analysis: [../qa/test-summary-report.md](../qa/test-summary-report.md).

