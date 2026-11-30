# 04 — Business Workflows, Rules & Edge Cases

**Status:** Draft for review.

---

## 1. Business workflows

### WF-1 — User onboarding (Administrator)
1. The admin creates an employee account: **Employee ID**, name, department/designation (optional), email (optional), role, and a temporary password.
2. The system saves the user with `must_change_password = true` and logs `CREATE`.
3. On first login, the user is sent straight to "Change password" and cannot open any other page until they do.
4. Later the admin can change the role (logged as `ROLE_CHANGE` with old/new values) or deactivate the user (logged as `DEACTIVATE`). A deactivated user's open session stops working on their next request.

### WF-2 — Login with throttling
1. The employee submits their Employee ID + password.
2. If the account is locked (`locked_until` is in the future), the system shows a generic "Invalid credentials or account temporarily locked" message.
3. Wrong password → `failed_login_count += 1`, log `LOGIN_FAILED`. On the 5th failure, set `locked_until = now + 15 min` and log `ACCOUNT_LOCKED`.
4. Correct password → reset the counter, log `LOGIN`, redirect to the dashboard (or to a safe `?next=` URL).
5. A session ends after 30 minutes without activity.

### WF-3 — Product setup (Manager/Admin)
1. Create the category if needed.
2. Create the product: SKU, name, category, unit, cost/selling price, reorder level, optional preferred supplier. Stock starts at **0**.
3. Opening stock is entered as a stock adjustment with reason `OPENING_BALANCE` (WF-5), so even opening stock goes through the ledger.

### WF-4 — Stock issue (any role)
1. The user picks an active product, enters the quantity and reason (`DISPATCH`, `INTERNAL_USE`, `OTHER` + note).
2. The service runs **in one transaction**: lock the product row (`SELECT … FOR UPDATE`) → check `quantity ≤ on hand` → create a `StockMovement(ISSUE, −qty, balance_after)` → update `quantity_on_hand` → log `STOCK_ISSUE`.
3. If the new on-hand quantity is at or below the reorder level, the product shows as **Low** on the dashboard and in the low-stock report.

### WF-5 — Stock adjustment (any role)
1. The user picks the product, direction (in/out), quantity, reason (`COUNT_CORRECTION`, `DAMAGED`, `EXPIRED`, `OPENING_BALANCE`, `OTHER`) and a note (required for `OTHER`).
2. Same transaction pattern as WF-4. An adjustment out cannot take stock below zero.
3. Mistakes are fixed with an **opposite adjustment**. History is never rewritten.

### WF-6 — Purchase order lifecycle

```mermaid
stateDiagram-v2
    [*] --> DRAFT : create
    DRAFT --> SUBMITTED : submit (needs ≥1 line, active supplier)
    DRAFT --> [*] : delete draft
    SUBMITTED --> APPROVED : approve (Manager/Admin, not the creator)
    SUBMITTED --> REJECTED : reject (reason required)
    REJECTED --> DRAFT : reopen (revise)
    REJECTED --> CANCELLED : cancel (reason)
    SUBMITTED --> CANCELLED : cancel (reason)
    APPROVED --> PARTIALLY_RECEIVED : receive some
    APPROVED --> RECEIVED : receive all
    APPROVED --> CANCELLED : cancel (reason, nothing received yet)
    PARTIALLY_RECEIVED --> PARTIALLY_RECEIVED : receive more
    PARTIALLY_RECEIVED --> RECEIVED : remaining received
    PARTIALLY_RECEIVED --> CLOSED : short close (reason)
    RECEIVED --> [*]
    CLOSED --> [*]
    CANCELLED --> [*]
```

**Steps**
1. **Create (DRAFT)** — any role. Choose an active supplier, add lines (active product, quantity > 0, unit cost ≥ 0, which defaults to the product's cost price). Drafts can be edited freely; only drafts can be deleted.
2. **Submit (DRAFT → SUBMITTED)** — the creator (or a Manager/Admin). Needs at least one line and an active supplier, and every product must still be active. The PO is now read-only.
3. **Approve (SUBMITTED → APPROVED)** — a Manager/Admin who did **not** create the PO.
   **Reject (SUBMITTED → REJECTED)** — same people; a reason is required and stored. The creator can **reopen** it (REJECTED → DRAFT), fix it and submit again. (Changed in step 5: rejection is now its own state.)
4. **Receive (APPROVED / PARTIALLY_RECEIVED)** — any role. For each line, enter the quantity received now (0 up to the outstanding amount). In one transaction: create a GoodsReceipt + lines → create a `RECEIPT` stock movement for each line (with product rows locked) → update `quantity_received` → set the PO status to PARTIALLY_RECEIVED or RECEIVED → log `PO_RECEIVE`.
5. **Short close (PARTIALLY_RECEIVED → CLOSED)** — Manager/Admin, when the supplier will not deliver the rest. A reason is required. No stock effect.
6. **Cancel (SUBMITTED / APPROVED → CANCELLED)** — Manager/Admin, only if **nothing** has been received. A reason is required.

### WF-7 — Reporting
1. The user opens a report, sets filters (date range, category, supplier, status), and views the paginated results.
2. "Export CSV" downloads the **same filtered data** (no pagination) and logs `EXPORT`.

### WF-8 — Store requisition (added in step 6)

```mermaid
stateDiagram-v2
    [*] --> DRAFT : create (any employee)
    DRAFT --> SUBMITTED : submit
    DRAFT --> [*] : delete draft
    SUBMITTED --> APPROVED : approve (Manager/Admin, not the requester)
    SUBMITTED --> REJECTED : reject (reason)
    REJECTED --> DRAFT : reopen
    SUBMITTED --> CANCELLED : cancel (requester or Manager)
    APPROVED --> CANCELLED : cancel (nothing issued)
    REJECTED --> CANCELLED : cancel
    APPROVED --> PARTIALLY_ISSUED : issue some (store, not the requester)
    APPROVED --> ISSUED : issue all
    PARTIALLY_ISSUED --> ISSUED : issue the rest
    PARTIALLY_ISSUED --> CLOSED : close (reason)
```

Issuing creates one stock ISSUE movement per line (reason "Internal use / production") in a single transaction; if any item is short in the store, nothing is issued.

---

## 2. Business rules

| ID | Rule |
|---|---|
| BR-01 | A product's SKU is unique, ignoring upper/lower case, and is saved in upper case. |
| BR-02 | Prices are ≥ 0 with 2 decimal places. A selling price lower than the cost price is **allowed but shows a warning**. |
| BR-03 | `quantity_on_hand` changes only through stock movements (issue, adjustment, receipt). It cannot be edited on any form or API. |
| BR-04 | Stock can never go below zero. |
| BR-05 | All quantities are whole numbers from 1 to 1,000,000 per transaction (the upper limit catches typing mistakes). |
| BR-06 | Every issue and adjustment needs a reason; reason `OTHER` also needs a note. |
| BR-07 | Stock movements and activity log entries cannot be edited or deleted. |
| BR-08 | Inactive products cannot be added to new POs, issued, or adjusted **in**. They can still be adjusted **out** (to clear remaining stock). |
| BR-09 | A product or supplier that appears on an open PO cannot be deactivated. |
| BR-10 | Inactive suppliers cannot be chosen for new POs, and a PO with an inactive supplier cannot be submitted. |
| BR-11 | Only DRAFT POs can be edited or deleted. |
| BR-12 | A product appears at most once on each PO. |
| BR-13 | A Manager cannot approve or reject a PO they created. Administrators are exempt (full access). |
| BR-14 | Total received on a PO line can never be more than the quantity ordered (over-delivery is not accepted — decision D8). |
| BR-15 | A PO can be cancelled only if nothing has been received; once anything has been received it can only be short-closed. |
| BR-16 | Stock is valued at the product's current `cost_price` (standard cost — decision D5). Receiving goods does **not** change `cost_price` automatically. |
| BR-17 | A product is "Low stock" when `0 < on hand ≤ reorder level`, and "Out of stock" when on hand = 0. A reorder level of 0 means "never low". |
| BR-18 | Expected delivery date cannot be earlier than the order date. |
| BR-19 | The last active administrator cannot be deactivated or demoted. Admins cannot deactivate or demote themselves. |
| BR-21 | A category that still has active products cannot be deactivated; a product can only be reactivated if its category is active. (Added in step 3.) |
| BR-22 | Nobody approves or issues a requisition they requested themselves (Administrators exempt). Requested quantities may exceed stock; issued quantities may not. (Added in step 6.) |
| BR-20 | Every create, update, status change, stock movement, login event and export is recorded in the activity log, with who did it and when. |
| BR-23 | When an employee resigns or is terminated, their login account is deactivated in the same transaction and cannot be reactivated while they have left. The last active Administrator cannot be marked as having left, and nobody can mark themselves. (Added in Phase 2.) |
| BR-24 | A department with working employees or active sub-departments, or a designation held by working employees, cannot be deactivated. Departments cannot be placed under themselves or their own sub-departments; reporting lines cannot loop; a leaver cannot be a line manager. (Added in Phase 2.) |
| BR-25 | Every login account belongs to exactly one employee (HR) record with the same Employee ID; the name and email are kept identical on both. Not every employee needs a login. An email address belongs to one employee only. (Added in Phase 2.) |
| BR-26 | HR Officers and General Employees may raise store requisitions but see and open only their own; store issues and other people's requisitions return 403. (Added in Phase 2.) |
| BR-27 | Stock is kept per warehouse. A movement can never take a warehouse below zero, even when other warehouses hold enough. An inactive warehouse cannot receive stock (it may still send it out). Exactly one active storage warehouse is the default; a warehouse that holds stock, or is the default, cannot be deactivated. (Week 1.) |
| BR-28 | A stock transfer (or a putaway: receiving area → storage) posts a TRANSFER_OUT and a TRANSFER_IN for every line in one transaction — all lines or none; the item totals do not change. The two warehouses must differ; one line per item. (Week 1.) |
| BR-29 | Approval policies decide whether a stock transfer or a damage report needs approval (by role, from a value). Without a policy: damage needs a Manager, transfers need none. Stock moves only when the document is posted; approval re-checks the stock. Approvers are the policy role or an Administrator and never the creator (Administrators exempt, D6); a rejection needs a reason. (Week 1.) |
| BR-31 | Double entry: a voucher is posted only with at least two lines, each a debit or a credit, and debits = credits > 0. Nobody posts a voucher they created — no exemption (D15). Posted vouchers are never edited or deleted; a manual voucher is corrected by a reversal voucher; system vouchers are corrected through their documents. Control accounts (inventory, payables, receivables, goods received not invoiced) cannot be used on manual vouchers. (Week 2.) |
| BR-32 | Every stock movement posts its value in the same transaction (D16): receipts at the order price (Dr Inventory / Cr Goods received not invoiced), issues (Dr Store consumption, or Cost of goods sold for dispatches / Cr Inventory), damage and expiry (Dr Stock losses), count corrections (Stock count adjustments), opening balances (Cr Owner's capital); transfers post nothing. The Inventory account therefore equals the stock value at cost. (Week 2.) |
| BR-33 | Purchase requisition (PR-…): Draft → Submitted → Approved / Rejected → Ordered (or Cancelled). Only the requester submits or cancels it; a Manager or Administrator approves or rejects it, never their own (Administrators exempt, D6); rejecting needs a reason. Quantities 1–1,000,000, one line per item. (Week 2.) |
| BR-34 | Comparative statement (CS-…): one per approved requisition; one quotation per supplier, every item priced. A Manager who did not prepare the statement chooses the supplier; anything but the cheapest total needs a written justification. Choosing creates the purchase order (draft, at the quoted prices) and marks the requisition Ordered; the statement is then closed. (Week 2.) |
| BR-35 | Purchase invoice (PI-…): one per goods receipt; its total must equal the received quantities × the order price (three-way match: PO, GRN, invoice); the supplier's invoice number is unique per supplier; due date ≥ invoice date. Posts Dr Goods received not invoiced / Cr Accounts payable. Receipts recorded before accounting started are already in the opening balance and are not invoiced. (Week 2.) |
| BR-36 | Supplier payment (SP-…): from an active bank or cash account, allocated to that supplier's open invoices, never more than is outstanding (also a database check). Posts Dr Accounts payable / Cr the bank or cash account; the invoice becomes Partially paid or Paid. (Week 2.) |
| BR-37 | Sales prices come from the price chart: the price valid on the order date (DOC bookings: on the hatch date), else the item's selling price. Prices are never typed on an order. One price per item and date. (Week 2.) |
| BR-38 | DOC bookings (BK-…) are for day-old chick items (item group DOC) and a hatch date not in the past. The booking distribution allocates the chicks available from a hatch to its open bookings first come, first served; a booking that gets nothing stays open. A confirmed booking becomes one DOC sales order at the booking rate; chick items cannot be put on feed orders. (Week 2.) |
| BR-39 | Sales order (SO-…): Draft → Submitted → Approved / Rejected → Partially delivered → Delivered (or Cancelled while nothing is delivered). Only the creator (or a Manager) submits or cancels; a Manager or Administrator approves or rejects, never their own order (Administrators exempt, D6). Approval is refused when the customer's unpaid invoices + not-yet-invoiced open orders + this order exceed the credit limit. (Week 2.) |
| BR-40 | Delivery order (DO-…): only for approved orders, never more than still to deliver or than the warehouse holds; all lines or none. It takes the stock out at once (issue, reason Dispatch) and posts its cost (Dr Cost of goods sold / Cr Inventory). (Week 2.) |
| BR-41 | Sales invoice (INV-…): one per delivery order, amount = delivered quantities × order prices (cannot be typed); posts Dr Accounts receivable / Cr Sales — feed or Sales — day-old chicks. Money receipts (MR-…) go into an active bank or cash account, never more than still due (also a database check), and post Dr bank / Cr Accounts receivable. (Week 2.) |
| BR-42 | Vehicles are used (schedule or trip) only while active and while all four papers — fitness, tax token, insurance, route permit — are valid on the day; a hired vehicle names its owner. Drivers need a licence number and expiry (database check) and a licence valid on the day; helpers need none. Papers and licences expiring within 30 days are listed on the schedule page and in the transport report. (Week 3.) |
| BR-43 | No double booking: a vehicle, driver or helper cannot have two schedules, two trips, or a schedule and a trip on the same day (cancelled ones do not count). The check and the booking happen in one transaction with the vehicle and crew rows locked. (Week 3.) |
| BR-44 | Transport expenses (TE-…) and vehicle rent (TR-…) are paid from an active bank or cash account, not dated in the future, and posted at once (Dr Transport costs or Vehicle rent / Cr bank or cash). Rent is only for hired vehicles and rent periods of one vehicle never overlap. (Week 3.) |
| BR-45 | Distribution trip (TRIP-…): carries dispatched delivery orders that are on no other active trip; Planned → Vehicle assigned (Vehicle Distribution, Managers) → On the road (not before the trip date) → Completed; Planned or assigned trips can be cancelled. Completing records the distance and which deliveries reached the customer — those become Delivered in Sales, the rest are free for another trip. (Week 3.) |
| BR-46 | Trip bill (TB-…): one per completed trip, amount = distance × rate per km + other charges, posted at once to Transport costs. (Week 3.) |
| BR-47 | IT tickets (TKT-…): every employee raises tickets and sees only their own — another person's ticket answers "not found". IT (Administrators) assigns to someone in IT, starts, and resolves with a written resolution (database check); the requester closes a resolved ticket or reopens it with a reason. No comments on closed tickets. (Week 3.) |
| BR-30 | Master data (item groups, banks, terms & conditions, sales people, warehouses, approval policies) is deactivated, never deleted. An item group with active categories cannot be deactivated; a sales person must be a working employee; one approval policy per document type. (Week 1.) |

---

## 3. Edge cases (each becomes at least one test case)

### Concurrency & duplicate submission
| ID | Situation | Expected behaviour |
|---|---|---|
| EC-01 | Two users issue the last 5 units of the same product at the same moment. | Row lock makes them run one after the other; the second fails with "insufficient stock". On hand stays ≥ 0. |
| EC-02 | A user double-clicks "Receive" or refreshes the page after posting. | Redirect after POST; the submit button is disabled after the first click; the outstanding quantity is re-checked under the lock, so a second identical receipt that would exceed the order is rejected. |
| EC-03 | Two managers approve the same PO at the same time. | The status is checked again under a lock; the second gets "PO is no longer in SUBMITTED state". |
| EC-04 | A PO is cancelled while someone else has the receive form open. | Receiving fails with a clear message; no stock movement is created. |
| EC-05 | An admin deactivates a user who is in the middle of a session. | That user's next request is treated as logged out. |
| EC-06 | A user's role is downgraded while they are logged in. | The new permissions apply on the next request. |

### Input boundaries
| ID | Situation | Expected behaviour |
|---|---|---|
| EC-07 | Quantity 0, −1, 1.5, 1,000,001, empty, letters. | Rejected with a field error. |
| EC-08 | Price −0.01, 0, 0.001, 9,999,999,999.99, 10,000,000,000.00. | 0 and the maximum are accepted; the others are rejected. |
| EC-09 | SKU `abc-1` when `ABC-1` already exists; SKU with spaces at either end. | Duplicate rejected; spaces trimmed. |
| EC-10 | Very long text, Unicode/Bangla text, emoji, HTML/`<script>` in a name. | Saved correctly up to the field limit; shown escaped (no XSS). |
| EC-11 | Expected date earlier than the order date. | Rejected. |
| EC-12 | Search text with `%`, `_`, `'`, `\`. | Treated as plain text; no error. |

### State and lifecycle
| ID | Situation | Expected behaviour |
|---|---|---|
| EC-13 | Submit a PO with no lines. | Rejected. |
| EC-14 | Receive against a DRAFT, SUBMITTED, CANCELLED, CLOSED or RECEIVED PO (tampered URL/API call). | 409 / error message; nothing changes. |
| EC-15 | Receive a quantity bigger than what is outstanding. | Rejected for that line; **the whole receipt is rolled back** (all lines or none). |
| EC-16 | Receipt where every line quantity is 0. | Rejected ("nothing to receive"). |
| EC-17 | A product is deactivated after being added to a DRAFT PO. | Submitting fails with a list of the inactive products. |
| EC-18 | Editing a PO after it has been submitted (POST directly to the edit URL). | 409 / error message. |
| EC-19 | Adjusting out more than is on hand. | Rejected. |
| EC-20 | Changing a product's cost price after it was received. | Allowed; the valuation report uses the new cost (BR-16); old PO lines keep their own unit cost. |

### Empty and large data
| ID | Situation | Expected behaviour |
|---|---|---|
| EC-21 | Brand-new system with no data. | Dashboard and reports show friendly "no data yet" messages; no division-by-zero errors. |
| EC-22 | 5,000 products and 50,000 movements. | List pages stay paginated and load in under 1 s locally (see NFR). |
| EC-23 | CSV export of an empty result. | A CSV with just the header row. |
| EC-24 | A report date range where the start is after the end. | Validation error. |

### Authentication & account
| ID | Situation | Expected behaviour |
|---|---|---|
| EC-25 | 5 wrong passwords, then the correct one. | Locked for 15 minutes; the same generic message is shown in both cases. |
| EC-26 | Login with an unknown Employee ID. | Same generic message and similar response time as a wrong password (prevents finding valid Employee IDs). |
| EC-27 | `?next=https://evil.example` on the login page. | Ignored; redirect to the dashboard. |
| EC-28 | Deactivating the last active admin, or an admin deactivating themselves. | Blocked. |
| EC-29 | A user with `must_change_password` tries to open any other page. | Redirected to "Change password". |

---

## 4. Assumptions (please confirm or correct)

| ID | Assumption |
|---|---|
| A-1 | One company, one warehouse. |
| A-2 | One currency; shown as **BDT** unless you prefer another. |
| A-3 | Time zone **Asia/Dhaka** for display. |
| A-4 | There is no sales module; stock leaves only through "issue" and "adjustment out". |
| A-5 | Users are created by an admin; there is no public sign-up and no password reset by email (no email server needed). |
| A-6 | English-only user interface. |
