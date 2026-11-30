# Exploratory Testing Session — 2026-11-19

**Tester:** the developer, with scripted probes in a real browser (`tests/exploratory/probe_session.py`).
**Target:** development server (http://127.0.0.1:8001) with the fictional demo data. **Charters:** doc 07 §6.
**Rule:** every probe is an attack or odd input that must be refused, so the demo data must not change —
checked by comparing record counts and statuses before and after.

## Results: 25 of 25 probes behaved as expected; demo data unchanged

| Charter | Probe | Expected | Observed |
|---|---|---|---|
| EXP-03 privilege | Staff POSTs *approve* on a submitted sales order (valid session + CSRF token) | 403 | 403 |
| EXP-03 | Staff POSTs a money receipt on an invoice | 403 | 403 |
| EXP-03 | Staff POSTs a transport expense | 403 | 403 |
| EXP-03 | Staff opens Vehicle Distribution | 403 | 403 |
| EXP-03 | Staff opens *New GL voucher* | 403 | 403 |
| EXP-03 | Staff opens a sales order id that does not exist | 404 | 404 |
| EXP-01 integrity | Tampered delivery quantity 999999 on a 3,000-chick order | form error, nothing dispatched | 200 + error, 0 deliveries |
| EXP-01 | Quantity −5 | same | same |
| EXP-01 | Quantity 3001 (one more than ordered) | same | same |
| EXP-01 | Quantity "abc" | same | same |
| EXP-02 state | Manager approves an already delivered order | refused, status unchanged | refused, still *Delivered* |
| EXP-02 | Manager approves a draft | refused | refused, still *Draft* |
| EXP-02 | Money receipt of ৳352,001 on an invoice with ৳352,000 due | refused, no receipt | refused, receipts unchanged |
| EXP-04 odd input | Customer search in Bengali (রহমান পোল্ট্রি) | 200 | 200 |
| EXP-04 | Customer search of 5,000 characters | 200 | 200 |
| EXP-04 | Customer search containing `<script>` | shown, not run | not run |
| EXP-04 | IT ticket title of 151 characters (limit 150) | form error, no ticket | form error, 0 tickets |
| EXP-04 | Sales order quantity `1e3`, `-1`, `0`, `1000001` | form error, no order | form error each time, order count unchanged |
| EXP-05 reports | Profit & loss with start date after end date | message, no figures | message shown |
| EXP-05 | Sales report for an empty future month | empty report | rendered empty |
| EXP-05 | CSV export with the invalid date range | not exported | HTML page, no CSV |
| — | Demo data before = after | identical | identical |

## Findings
- **DEF-001** (found in the same session by browser test E2E-11): *Stock on hand* scrolled sideways at 375 px.
  The probe that measured every element wider than the screen pointed to the action-button row; fixed and re-measured
  at 375 px (page now exactly 375 px). A sweep of 25 other main pages at 375 px found no other overflow.
- No security, integrity or state defect was found by the charters EXP-01…05.

## Not covered in this session
- Back-button / multiple-tab behaviour was exercised by repeated POSTs, not by literally pressing Back in two tabs.
- Firefox and a 768 px tablet width (Chromium only, phone and desktop widths).
