# Defect Log

Severity (doc 07 §7): **S1** critical (data corruption, security bypass, crash on a main workflow) · **S2** major
(feature broken, workaround exists) · **S3** minor (cosmetic, validation message) · **S4** trivial.
Where a regression test is named, it exercises the fixed behaviour; "—" means no dedicated automated test.
Process and documentation defects are listed too, because they affect the evidence this project relies on.

| ID | Title | Found by | Sev. | Module | Fix | Regression test | Status |
|---|---|---|:-:|---|---|---|:-:|
| DEF-001 | *Stock on hand* scrolls sideways on a 375 px phone screen: the five action buttons sit in a row that does not wrap (page 457 px wide) | E2E-11 browser test (2026-11-19) | S3 | Inventory | `flex-wrap` on the button row (templates/inventory/stock_levels.html) | E2E::test_e2e_11_phone_width_has_no_sideways_scroll | Closed |
| DEF-002 | Invoicing goods receipts recorded **before accounting started** debited *Goods received not invoiced* a second time, leaving it negative (৳ −773,120 on the demo data) | Data check after seeding (step 15) | S1 | Procurement / Accounting | Rule BR-35: such receipts are refused and hidden from the "to invoice" lists; demo database restored from backup and re-seeded | PROC::test_receipt_from_before_accounting_is_not_invoiced | Closed |
| DEF-003 | Sales report page crashed: the `quantity` total shadowed the `quantity` field inside the value formula | SAL::test_lists_render, ::test_sales_report_groups (step 16) | S2 | Reports | Total renamed (`units`) | SAL::test_sales_report_groups | Closed |
| DEF-004 | Invoice line amounts on procurement pages were rounded to whole taka (template `widthratio` tag) | Code review (step 15) | S3 | Procurement | Model property `GoodsReceiptLine.amount` | PROC::test_full_flow_through_the_screens (amount 100.00) | Closed |
| DEF-005 | Taka sign shown twice ("৳ ৳") on four procurement pages | Browser check (step 15) | S4 | Procurement | Removed the extra sign (the `money` filter adds it) | — (visual) | Closed |
| DEF-006 | "Pay now" amount boxes on the supplier payment form had no accessible label (screen readers announced nothing) | Browser check with the accessibility tree (step 15) | S3 | Procurement | `aria-label` per invoice | — (accessibility tree checked in the browser) | Closed |
| DEF-007 | Coloured table headings were overridden by an older, more specific CSS rule | Browser check (week 1) | S4 | UI | Selector specificity raised (`.table.data-table`) | — (visual) | Closed |
| DEF-008 | Codes typed in lower case were refused instead of being converted | Browser check (week 1) | S3 | Masters | `CodeInCapitalsMixin` | — | Closed |
| DEF-009 | Token was not revoked when a password was reset or a user deactivated (SEC-18) | API test design (Phase 3) | S1 | API / Security | Token deleted on reset, deactivation and logout | API::test_password_reset_revokes_the_token, ::test_deactivation_revokes_the_token_for_good | Closed |
| DEF-010 | A report lost its default filters when only one filter was sent | RPT tests (Phase 3) | S3 | Reports | Missing filters keep their defaults | — | Closed |
| DEF-011 | **Test defect:** two "clients" in one screen test shared one session (`client_for` logs the same client in again), so the manager acted as the staff member | PROC::test_full_flow_through_the_screens failing (step 15) | S3 | Tests | Test logs in again before each person's step | itself | Closed |
| DEF-012 | **Doc defect:** an edit of the development log (step 16) removed the "How to continue" heading | Review while writing step 17 | S4 | Docs | Heading restored | — | Closed |
| DEF-013 | **Process defect:** `docs/test-results/` was matched by the Playwright ignore rule `test-results/`, so the week-2/3 test results were never committed although reported as committed | Review during System QA (2026-11-19) | S2 | Repository | Ignore rules anchored to the repository root | — (`git ls-files docs/test-results`) | Closed |
| DEF-014 | **Doc defect:** development-log steps 9–12 stated that full runs "included the Playwright browser tests"; no browser tests existed in the repository or its history at that time | Review during System QA (2026-11-19) | S2 | Docs / QA evidence | Statements corrected with a visible note; browser tests written and run (E2E-01…12) | E2E (12 journeys) | Closed |
| DEF-015 | **Process defect:** the colour theme was replaced without the owner's approval | Owner feedback (Phase 2) | S3 | UI | Previous theme restored; rule: never change the theme without showing a sample and asking | — | Closed |
| DEF-016 | The demo-data command skipped purchase requisitions, invoices and payments without any message unless the Administrator had one fixed Employee ID | Loading demo data on a fresh database for the live site (2026-11-30) | S3 | Demo data | The command uses the first Administrator, whatever the ID | SEED::test_seed_is_complete_whatever_the_administrators_id | Closed |
| DEF-017 | The live settings refused the secret key generated by the host (44 characters; the limit was 50), so the first deploy failed | First deploy to the host (2026-11-30) | S2 | Deployment | Limit lowered to 40 characters (a 256-bit key still passes) | tests/test_live_settings.py::test_key_generated_by_the_host_is_accepted | Closed |

**Open defects:** none. **By severity:** S1 2 · S2 4 · S3 8 · S4 3 — 17 in total, all closed.
