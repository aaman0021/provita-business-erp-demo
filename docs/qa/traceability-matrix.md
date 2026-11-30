# Requirements Traceability Matrix

**Date:** 2026-11-19 · **Scope:** requirements (doc 05), business rules (doc 04) → automated tests.
Every test named here exists in the repository and passed in the runs recorded in
[../test-results/README.md](../test-results/README.md). Statuses are not estimates: a row is ✅ only when a named
test covers it, 🟡 when only part is covered, ⬜ when no test covers it yet.

**Legend:** ✅ covered and passing · 🟡 partly covered · ⬜ not tested · ➖ not built / superseded

**Test file keys**

| Key | File | Key | File |
|---|---|---|---|
| ACC | apps/accounting/tests/test_accounting.py | MOD | apps/core/tests/test_modules.py |
| EMP | apps/accounts/tests/test_employee_management.py | NAV | apps/core/tests/test_navigation.py |
| HR | apps/accounts/tests/test_hr_records.py | CRUD | apps/core/tests/test_crud.py |
| HRM | apps/accounts/tests/test_hr_migration.py | DS | apps/core/tests/test_design_system.py |
| LOGIN | apps/accounts/tests/test_login.py | SEED | apps/core/tests/test_helpers_and_seed.py |
| AMOD | apps/accounts/tests/test_models.py | DIST | apps/distribution/tests/test_distribution.py |
| PERM | apps/accounts/tests/test_permissions.py | LED | apps/inventory/tests/test_ledger_rules.py |
| API | apps/api/tests/test_api.py | ISCR | apps/inventory/tests/test_screens.py |
| AUD | apps/audit/tests/test_activity_log.py | WH | apps/inventory/tests/test_warehouses.py |
| CAT | apps/catalog/tests/test_models.py | WHM | apps/inventory/tests/test_warehouse_migration.py |
| PRD | apps/catalog/tests/test_products.py | ICON | apps/inventory/tests/test_concurrency.py |
| PCON | apps/purchasing/tests/test_concurrency.py | PROC | apps/purchasing/tests/test_procurement.py |
| PSCR | apps/purchasing/tests/test_screens.py | PWF | apps/purchasing/tests/test_workflow.py |
| RPT | apps/reports/tests/test_reports.py | RPT3 | apps/reports/tests/test_week3_reports.py |
| SR | apps/requisitions/tests/test_requisitions.py | SAL | apps/sales/tests/test_sales.py |
| SUP | apps/suppliers/tests/test_suppliers.py | TKT | apps/support/tests/test_support.py |
| TRN | apps/transport/tests/test_transport.py | E2E | tests/e2e/test_journeys.py (browser) |
| ARCH | tests/test_architecture.py | MATRIX | tests/test_url_permissions.py (every URL × anonymous + 5 roles) |

---

## 1. Functional requirements (doc 05)

| ID | Requirement (short) | Tests | Status |
|---|---|---|:-:|
| FR-AUTH-01 | Log in / log out | LOGIN::test_login_with_employee_id_redirects_to_dashboard, ::test_successful_login_and_logout_are_logged, ::test_logout_requires_post; E2E-01 | ✅ |
| FR-AUTH-02 | Inactive users cannot log in; sessions stop | LOGIN::test_inactive_employee_cannot_log_in, ::test_deactivated_employee_is_logged_out_on_next_request; MATRIX::test_inactive_user_session_is_rejected_everywhere | ✅ |
| FR-AUTH-03 | Lock after 5 failures for 15 min | LOGIN::test_account_locks_after_five_failures, ::test_four_failures_do_not_lock, ::test_locked_account_rejects_correct_password, ::test_lock_expires_after_lockout_period, ::test_successful_login_resets_failure_counter; API::test_lockout_applies_to_the_api_too | ✅ |
| FR-AUTH-04 | Session expires after 30 min idle | LOGIN::test_session_cookie_settings (settings checked; expiry not waited out in a browser) | 🟡 |
| FR-AUTH-05 | Change own password (min 8) | LOGIN::test_weak_new_passwords_rejected, ::test_changing_password_clears_the_flag; EMP::test_password_shorter_than_eight_rejected | ✅ |
| FR-AUTH-06 | Forced change of temporary password (built, switched off) | LOGIN::test_temporary_password_forces_change_before_anything_else; EMP::test_new_employee_must_change_password_when_setting_on | ✅ |
| FR-USR-01 | List / search / filter users | EMP::test_search_and_filters, ::test_special_characters_in_search_do_not_error, ::test_bad_page_numbers_are_handled | ✅ |
| FR-USR-02 | Create users with role | EMP::test_admin_creates_employee_with_role, ::test_duplicate_employee_id_rejected, ::test_non_admin_cannot_create_employee | ✅ |
| FR-USR-03 | Edit users, change roles | EMP::test_admin_changes_role_and_it_is_logged, ::test_role_change_applies_on_next_request, ::test_employee_id_cannot_be_changed | ✅ |
| FR-USR-04 | Deactivate / reactivate (BR-19) | EMP::test_admin_deactivates_and_reactivates, ::test_admin_cannot_deactivate_self, ::test_last_active_admin_cannot_be_deactivated | ✅ |
| FR-USR-05 | Reset password (blank = default) | EMP::test_reset_sets_temporary_password_and_unlocks, ::test_reset_with_blank_boxes_uses_default_password, ::test_reset_log_contains_no_password | ✅ |
| FR-DASH-01…04 | Dashboard figures | Superseded by decision D11: the dashboard is a module launcher and the figures moved to the module overview pages — MOD::test_inventory_overview_has_stock_figures_and_lists, ::test_manager_sees_stock_value, ::test_procurement_overview, ::test_dashboard_shows_only_module_tiles; ISCR::test_stock_value_only_for_managers | ✅ |
| FR-DASH-05 | "My draft / rejected POs" notice (Could) | PSCR::test_manager_sees_note_on_own_submitted_po covers the own-PO note only | 🟡 |
| FR-PRD-01 | Categories | PRD::test_manager_creates_and_edits_category, ::test_duplicate_category_name_rejected, ::test_category_with_active_products_cannot_be_deactivated | ✅ |
| FR-PRD-02 | Create products | PRD::test_manager_creates_product, ::test_staff_cannot_create_product, ::test_invalid_numbers_rejected | ✅ |
| FR-PRD-03 | Edit products, not on-hand | PRD::test_quantity_on_hand_cannot_be_posted, ::test_update_logs_changed_fields, ::test_staff_cannot_edit | ✅ |
| FR-PRD-04 | Deactivate / reactivate products | PRD::test_deactivate_and_reactivate, ::test_reactivation_needs_active_category | ✅ |
| FR-PRD-05 | List, search, filter, sort, paginate | PRD::test_search_filters_and_sort, ::test_stock_filter, ::test_unknown_sort_keys_are_ignored, ::test_list_uses_fixed_number_of_queries | ✅ |
| FR-PRD-06 | Product detail with stock and movements | ISCR::test_product_page_shows_movements | ✅ |
| FR-PRD-07 | Warning when selling below cost | PRD::test_selling_below_cost_shows_warning; CAT::test_selling_below_cost_flag | ✅ |
| FR-SUP-01 | Create / edit suppliers | SUP::test_manager_creates_supplier, ::test_update_logs_changes, ::test_duplicate_code_rejected | ✅ |
| FR-SUP-02 | Deactivate / reactivate (BR-09) | SUP::test_deactivated_supplier_not_offered_for_products; PWF::test_supplier_with_approved_po, ::test_allowed_once_po_is_cancelled_or_draft | ✅ |
| FR-SUP-03 | List and search suppliers | SUP::test_search_and_status_filter, ::test_staff_can_view_but_not_create | ✅ |
| FR-SUP-04 | Supplier detail lists its POs | SUP::test_detail_lists_products_with_this_supplier (products; the PO list on the page is not asserted) | 🟡 |
| FR-INV-01 | Stock levels with status, filters | ISCR::test_stock_levels_default_to_active_products; CAT::test_status_property_and_filter_agree | ✅ |
| FR-INV-02 | Stock issue with reason | LED::test_issue_reduces_stock_and_writes_ledger, ::test_wrong_reason_for_issue_rejected, ::test_reason_other_needs_a_note; ISCR::test_staff_issues_stock | ✅ |
| FR-INV-03 | Stock adjustment in / out | LED::test_adjust_in_and_out, ::test_cannot_adjust_out_below_zero, ::test_reason_must_match_direction | ✅ |
| FR-INV-04 | Movement history with filters | ISCR::test_ledger_filters, ::test_ledger_date_range_validation, ::test_ledger_date_range_includes_today | ✅ |
| FR-INV-05 | Atomic, safe under concurrency | ICON::test_two_people_issue_the_last_units_at_once, ::test_many_parallel_small_issues_add_up_exactly; LED::test_random_sequences_keep_invariants | ✅ |
| FR-INV-06 | `check_stock_integrity` command | LED::test_integrity_check_finds_tampering, ::test_integrity_command_exit_codes; WH::test_integrity_check_covers_every_warehouse | ✅ |
| FR-PUR-01 | Draft PO with lines | PSCR::test_staff_creates_draft_with_lines, ::test_no_lines_rejected; PWF::test_po_number_and_default_unit_cost; E2E-03 | ✅ |
| FR-PUR-02 | Edit / delete drafts | PSCR::test_edit_draft_replaces_lines, ::test_delete_draft, ::test_submitted_po_cannot_be_edited | ✅ |
| FR-PUR-03 | Submit with checks | PWF::test_submit_blocked_if_product_became_inactive, ::test_inactive_supplier_or_product_rejected | ✅ |
| FR-PUR-04 | Approve / reject (BR-13) | PWF::test_manager_cannot_approve_own_po, ::test_another_manager_can_approve, ::test_reject_needs_reason_then_revise_and_resubmit; PCON::test_two_managers_approve_at_once; E2E-03 | ✅ |
| FR-PUR-05 | Full / partial goods receipts | PWF::test_full_receipt_updates_stock_lines_and_status, ::test_partial_then_rest, ::test_over_receipt_rolls_back_everything; PCON::test_double_click_on_receive_cannot_over_receive; E2E-03 | ✅ |
| FR-PUR-06 | Short-close | PWF::test_cannot_cancel_after_receiving_but_can_close | ✅ |
| FR-PUR-07 | Cancel when nothing received | PWF::test_cannot_cancel_after_receiving_but_can_close; PCON::test_receive_and_cancel_race | ✅ |
| FR-PUR-08 | PO list filters, detail | PSCR::test_po_list_filters, ::test_buttons_follow_role_and_state, ::test_po_list_query_count | ✅ |
| FR-RPT-01 | Low-stock report | RPT::test_lists_low_and_out_but_not_healthy_stock, ::test_needed_quantity_and_level_filter | ✅ |
| FR-RPT-02 | Movement report | RPT::test_totals_in_out_and_net, ::test_defaults_to_the_last_30_days, ::test_bad_date_ranges_show_an_error_and_no_data | ✅ |
| FR-RPT-03 | Valuation (Manager/Admin) | RPT::test_valuation_total_is_cost_times_quantity, ::test_staff_cannot_open_management_reports | ✅ |
| FR-RPT-04 | Purchase summary | RPT::test_purchase_summary_ordered_received_outstanding | ✅ |
| FR-RPT-05 | CSV export, formula-safe | RPT::test_formula_like_text_is_defused, ::test_export_contains_every_row_not_just_one_page, ::test_invalid_filters_are_not_exported, ::test_export_has_a_row_limit; E2E-09 | ✅ |
| FR-AUD-01 | Events recorded | AUD::test_log_records_actor_entity_and_ip; PWF::test_every_step_is_logged; RPT::test_export_is_logged_with_report_filters_and_row_count | ✅ |
| FR-AUD-02 | Log viewer by role | RPT::test_manager_activity_log_hides_security_and_hr_entries; PERM::test_security_log_is_admin_only | ✅ |
| FR-AUD-03 | Log cannot be edited / deleted | AUD::test_entry_cannot_be_updated, ::test_entry_cannot_be_deleted, ::test_bulk_update_and_delete_blocked | ✅ |
| FR-API-01 | Token authentication | API::test_token_login_and_use, ::test_logout_deletes_the_token, ::test_password_reset_revokes_the_token, ::test_deactivation_revokes_the_token_for_good | ✅ |
| FR-API-02 | Endpoints use the same services / permissions | API::test_full_workflow, ::test_staff_cannot_approve, ::test_nobody_approves_their_own_order; MATRIX (API rows) | ✅ |
| FR-API-03 | Consistent JSON errors | API::test_no_credentials_is_401, ::test_create_validates_input, ::test_bad_quantities_are_rejected | ✅ |
| FR-API-04 | Paginated lists | API::test_product_filters (pagination not asserted on its own) | 🟡 |
| FR-API-05 | Postman collection in the repository | docs/postman/ exists; the collection was **not run** in this QA cycle | 🟡 |
| FR-MOD-01 | Module tiles per role | MOD::test_admin_dashboard_has_the_ten_modules_in_the_owners_order, ::test_new_roles_see_only_their_modules, ::test_dashboard_shows_only_module_tiles | ✅ |
| FR-MOD-02 | Module pages and "Coming soon" | MOD::test_each_module_has_the_owners_menus_in_order, ::test_planned_menus_are_shown_but_are_not_links; NAV::test_planned_menus_are_greyed_out_not_links | ✅ |
| FR-DATA-01 | Fictional seed command | SEED::test_seed_is_fictional_and_idempotent, ::test_seed_refuses_without_debug, ::test_seed_needs_an_admin | ✅ |

## 2. Non-functional requirements (doc 05 §2)

| ID | Requirement (short) | Evidence | Status |
|---|---|---|:-:|
| NFR-SEC-01 | Server-side permissions everywhere | MATRIX::test_every_url_is_covered + ::test_permission_matrix (every URL × anonymous + 5 roles); PERM (12 tests); EXP-03 probes | ✅ |
| NFR-SEC-02 | OWASP Top 10 that apply | XSS: EMP::test_xss_in_name_is_escaped, PRD::test_xss_in_name_is_escaped, E2E-10; CSRF: LOGIN::test_login_page_requires_csrf_token, E2E-12; open redirect: LOGIN::test_external_next_url_is_ignored; access control: MATRIX; CSV injection: RPT::test_safe_cell | ✅ |
| NFR-SEC-03 | Hashed passwords, no secrets, DEBUG off in demo | AMOD::test_password_is_hashed; `check --deploy` on demo settings: 4 HTTPS-only warnings (accepted for a local HTTP demo, see test summary §6) | 🟡 |
| NFR-REL-01 | All-or-nothing; invariants hold | LED::test_random_sequences_keep_invariants, ::test_database_rejects_inconsistent_rows; PWF::test_over_receipt_rolls_back_everything; WH::test_all_lines_or_none; SAL::test_cannot_deliver_more_than_in_stock; ACC::test_transfers_post_nothing_and_books_stay_balanced | ✅ |
| NFR-PERF-01 | < 1 s with 5,000 products / 50,000 movements | No timed large-data test exists | ⬜ |
| NFR-PERF-02 | No N+1 queries on lists | PRD::test_list_uses_fixed_number_of_queries; PSCR::test_po_list_query_count; ISCR::test_pages_use_fixed_number_of_queries; NAV::test_sidebar_uses_a_fixed_number_of_queries; MOD::test_launcher_uses_no_extra_queries_for_data | ✅ |
| NFR-USE-01 | Usable at 1366×768 and smaller | E2E journeys at 1366×768; E2E-11 at 375 px (phone) — found and fixed DEF-001; 768 px tablet not measured separately | 🟡 |
| NFR-USE-02 | Field-level errors, input kept | PSCR::test_over_receipt_field_error; ISCR::test_more_than_on_hand_shows_field_error; PROC::test_overpay_form_error; CRUD::test_validation_errors_come_back_on_the_form | ✅ |
| NFR-USE-03 | Success messages; confirmation for final actions | DS::test_confirm_dialog_present_on_app_pages; E2E-03/04/06/07 click through the confirmation dialog | ✅ |
| NFR-ACC-01 | Labels, keyboard, not colour-only | Status badges always carry text (DS::test_default_label_from_status); a missing input label was found and fixed (DEF-006, see the defect log). No Lighthouse audit or keyboard-only walkthrough run | 🟡 |
| NFR-COMP-01 | Chrome, Edge, Firefox | E2E on Chromium only — Firefox is not installed on the test machine | 🟡 |
| NFR-MAINT-01 | ruff clean; logic in services | `ruff check` clean; ARCH::test_no_upward_or_circular_imports, ::test_core_shell_does_not_import_business_apps | ✅ |
| NFR-TEST-01 | Coverage ≥ 90 % services / permissions, ≥ 80 % overall | Coverage run of 2026-11-19 — see test summary §3 | see summary |
| NFR-AUD-01 | Every state change traceable | AUD (7 tests); PWF::test_every_step_is_logged; EMP::test_admin_changes_role_and_it_is_logged; HR::test_status_change_is_logged | ✅ |
| NFR-PORT-01 | Fresh setup < 30 min from README | Not checked on a second machine | ⬜ |
| NFR-PRIV-01 | Fictional data only | SEED::test_seed_is_fictional_and_idempotent; review of the seed command | ✅ |
| NFR-LOG-01 | Server errors logged without secrets | LOGGING is configured (config/settings/base.py); no automated test; EMP::test_reset_log_contains_no_password covers the activity log only | 🟡 |

## 3. Business rules (doc 04)

| Rule | Short | Tests | Status |
|---|---|---|:-:|
| BR-01 | SKU unique, upper case | CAT::test_sku_trimmed_and_upper_cased, ::test_sku_unique_ignoring_case; PRD::test_duplicate_sku_rejected_case_insensitively | ✅ |
| BR-02 | Prices ≥ 0; below-cost warning | CAT::test_price_boundaries, ::test_negative_price_blocked_by_database; PRD::test_selling_below_cost_shows_warning | ✅ |
| BR-03 | On-hand only through movements | PRD::test_quantity_on_hand_cannot_be_posted; API::test_stock_ledger_cannot_be_changed_through_the_api | ✅ |
| BR-04 | Stock never below zero | LED::test_cannot_issue_more_than_on_hand; CAT::test_negative_stock_blocked_by_database; ICON (2) | ✅ |
| BR-05 | Quantities 1 … 1,000,000 | LED::test_invalid_quantities_rejected, ::test_maximum_quantity_accepted; PROC::test_quantity_range; EXP-04 | ✅ |
| BR-06 | Reason required; OTHER needs note | LED::test_reason_other_needs_a_note; ISCR::test_other_reason_requires_note | ✅ |
| BR-07 | Movements / log entries immutable | LED::test_movement_cannot_be_changed_or_deleted; AUD::test_entry_cannot_be_updated | ✅ |
| BR-08 | Inactive products only adjusted out | LED::test_cannot_issue_inactive_product, ::test_inactive_product_can_only_be_adjusted_out | ✅ |
| BR-09 | No deactivation while on open PO | PWF::test_product_on_submitted_po, ::test_supplier_with_approved_po | ✅ |
| BR-10 | Inactive supplier not on new POs | PWF::test_inactive_supplier_or_product_rejected; PSCR::test_inactive_supplier_not_offered | ✅ |
| BR-11 | Only drafts edited / deleted | PSCR::test_submitted_po_cannot_be_edited; PWF::test_state_transition_table | ✅ |
| BR-12 | Product once per PO | PWF::test_same_product_twice_rejected; PSCR::test_duplicate_product_lines_rejected | ✅ |
| BR-13 | No approving own PO (admin exempt) | PWF::test_manager_cannot_approve_own_po, ::test_admin_can_approve_own_po; PSCR::test_manager_posting_approve_on_own_po_gets_403 | ✅ |
| BR-14 | No over-delivery | PWF::test_over_receipt_rolls_back_everything, ::test_database_refuses_received_more_than_ordered | ✅ |
| BR-15 | Cancel only before receipt, else close | PWF::test_cannot_cancel_after_receiving_but_can_close | ✅ |
| BR-16 | Valuation at cost price | RPT::test_valuation_total_is_cost_times_quantity; CAT::test_stock_value | ✅ |
| BR-17 | Low / out of stock definition | CAT::test_status_property_and_filter_agree; RPT::test_lists_low_and_out_but_not_healthy_stock | ✅ |
| BR-18 | Expected date ≥ order date | PWF::test_expected_date_before_order_date_rejected | ✅ |
| BR-19 | Last admin protected; no self-demotion | EMP::test_last_active_admin_cannot_be_demoted, ::test_admin_cannot_change_own_role; PERM::test_admin_cannot_deactivate_or_change_role_of_self | ✅ |
| BR-20 | Everything logged | AUD::test_log_records_actor_entity_and_ip; LOGIN::test_successful_login_and_logout_are_logged; RPT::test_export_is_logged_with_report_filters_and_row_count | ✅ |
| BR-21 | Category rules on deactivation | PRD::test_category_with_active_products_cannot_be_deactivated, ::test_reactivation_needs_active_category | ✅ |
| BR-22 | No issuing own requisition | SR::test_requester_cannot_issue_own_requisition, ::test_manager_cannot_approve_own_requisition | ✅ |
| BR-23 | Leavers lose their login | HR::test_leaver_account_is_deactivated_in_the_same_step, ::test_leaver_cannot_log_in, ::test_leaver_account_cannot_be_reactivated | ✅ |
| BR-24 | Department / designation deactivation | HR::test_department_with_working_employees_cannot_be_deactivated, ::test_designation_in_use_cannot_be_deactivated, ::test_department_cannot_be_placed_under_its_own_child | ✅ |
| BR-25 | One HR record per login | HR::test_every_login_has_a_record_with_the_same_employee_id, ::test_second_account_for_the_same_record_is_refused; HRM::test_hr_data_migration_forward_and_backward | ✅ |
| BR-26 | HR / employees see own requisitions | HR::test_general_employee_lists_only_their_own, ::test_general_employee_cannot_open_someone_elses | ✅ |
| BR-27 | Stock per warehouse | WH::test_cannot_take_more_than_is_in_that_warehouse, ::test_inactive_warehouse_cannot_receive_but_can_send, ::test_only_one_default_warehouse_in_the_database; WHM::test_stock_moves_into_main_warehouse_and_back | ✅ |
| BR-28 | Transfers all lines or none | WH::test_transfer_moves_stock_and_keeps_the_total, ::test_all_lines_or_none, ::test_putaway_goes_from_receiving_into_storage | ✅ |
| BR-29 | Approval policies | WH::test_policy_holds_the_transfer_until_a_manager_approves, ::test_minimum_value_decides_whether_approval_is_needed, ::test_inactive_policy_falls_back_to_the_default | ✅ |
| BR-30 | Master data never deleted | CRUD::test_deactivate_and_reactivate_are_logged, ::test_item_group_with_active_categories_cannot_be_deactivated, ::test_one_policy_per_document | ✅ |
| BR-31 | Double entry; maker–checker; reversal | ACC::test_invalid_vouchers_are_refused, ::test_nobody_posts_their_own_voucher_not_even_admins, ::test_reversal_cancels_a_posted_voucher, ::test_posted_vouchers_cannot_be_deleted; E2E-06 | ✅ |
| BR-32 | Stock movements post their value | ACC::test_stock_movements_post_their_value, ::test_goods_receipt_is_valued_at_the_order_price, ::test_transfers_post_nothing_and_books_stay_balanced | ✅ |
| BR-33 | Purchase requisition workflow | PROC::test_draft_submit_approve, ::test_manager_cannot_approve_own_requisition, ::test_reject_needs_reason, ::test_only_the_requester_submits | ✅ |
| BR-34 | Comparative statement | PROC::test_choose_cheapest_creates_draft_po_at_quoted_prices, ::test_not_cheapest_needs_justification, ::test_preparer_cannot_choose, ::test_every_line_priced_and_one_quote_per_supplier | ✅ |
| BR-35 | Purchase invoice, three-way match | PROC::test_invoice_posts_grni_to_payable, ::test_three_way_match_refuses_a_wrong_total, ::test_partial_receipt_is_invoiced_at_received_quantity, ::test_receipt_from_before_accounting_is_not_invoiced | ✅ |
| BR-36 | Supplier payment | PROC::test_partial_then_full_payment, ::test_overpayment_refused_and_nothing_posted, ::test_paid_cannot_exceed_amount_in_database | ✅ |
| BR-37 | Prices from the price chart | SAL::test_price_chart_date_wins_over_selling_price, ::test_order_takes_the_chart_price, ::test_one_price_per_item_and_date | ✅ |
| BR-38 | DOC bookings, first come first served | SAL::test_booking_rate_from_price_chart_on_hatch_date, ::test_distribution_first_come_first_served, ::test_doc_order_from_confirmed_booking_only, ::test_chicks_not_on_feed_orders | ✅ |
| BR-39 | Sales order workflow, credit limit | SAL::test_credit_limit_blocks_approval, ::test_credit_counts_open_orders_and_unpaid_invoices, ::test_manager_cannot_approve_own_order; E2E-04, E2E-05 | ✅ |
| BR-40 | Delivery order | SAL::test_delivery_takes_stock_out_and_posts_cogs, ::test_cannot_deliver_more_than_ordered, ::test_cannot_deliver_more_than_in_stock; EXP-01 | ✅ |
| BR-41 | Sales invoice and receipts | SAL::test_invoice_posts_receivable_and_sales, ::test_doc_sales_go_to_the_doc_sales_account, ::test_receipts_partial_then_full, ::test_received_cannot_exceed_amount_in_database | ✅ |
| BR-42 | Vehicle papers, driver licence | TRN::test_expired_papers_block_booking, ::test_expired_licence_blocks_booking, ::test_driver_needs_licence_in_database; DIST::test_expired_papers_and_wrong_crew_refused | ✅ |
| BR-43 | No double booking | TRN::test_vehicle_not_booked_twice, ::test_driver_not_booked_twice; DIST::test_vehicle_not_on_two_trips_the_same_day, ::test_schedule_and_trip_see_each_other | ✅ |
| BR-44 | Expenses and rent posted | TRN::test_expense_posts_transport_costs, ::test_expense_rules, ::test_rent_only_for_hired_vehicles_and_never_twice | ✅ |
| BR-45 | Trip workflow | DIST::test_plan_assign_dispatch, ::test_complete_confirms_delivered_and_returns_the_rest, ::test_delivery_only_on_one_active_trip; E2E-07 | ✅ |
| BR-46 | Trip bill | DIST::test_bill_amount_and_posting, ::test_only_completed_trips_billed | ✅ |
| BR-47 | IT tickets, own only | TKT::test_requesters_see_only_their_own, ::test_full_workflow, ::test_other_peoples_tickets_are_not_found; E2E-08; MATRIX (404 for all five roles) | ✅ |

## 4. Summary

| Group | Items | ✅ | 🟡 | ⬜ |
|---|---:|---:|---:|---:|
| Functional requirements (counting FR-DASH-01…04 as four) | 57 | 52 | 5 | 0 |
| Non-functional requirements (NFR-TEST-01 counted in the test summary) | 16 | 9 | 5 | 2 |
| Business rules | 47 | 47 | 0 | 0 |

Every **Must** functional requirement has at least one passing test, except two that are only partly covered: FR-API-04
(pagination not asserted on its own) and FR-API-05 (Postman collection not run in this cycle) — see the test summary §5.
