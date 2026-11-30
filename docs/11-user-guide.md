# 11 — User Guide

How to use Provita Business ERP. This guide grows as each module is added.

---

## 1. Logging in
1. Open http://127.0.0.1:8001 in your browser.
2. Enter your **Employee ID** (for example `PG-1234`). Upper or lower case both work.
3. Enter your password and click **Log in**.

| Situation | What happens |
|---|---|
| Wrong ID or password | "Invalid Employee ID or password, or the account is temporarily locked." |
| 5 wrong passwords in a row | The account is locked for 15 minutes. An Administrator can unlock it at once by resetting the password. |
| Account deactivated | You cannot log in. Contact the Administrator. |
| No activity for 30 minutes | You are logged out automatically. |
| Forgot password | Click **Forgot password?** — ask your Administrator to reset it. |

Your Employee ID and first password are given to you by the Administrator.

## 2. Finding your way around
- **Company and project:** the top bar shows *Provita Feed Limited* and the project *Provita Feed & Chicks*.
- **Home page (module launcher):** the ten modules (Administration, Inventory, Master, Accounting, Procurement, Sales, Distribution, Transportation, Reports, IT Support) — the ones your role can open. Modules still being built show **Coming soon**. Type in **Find a module** (or press <kbd>/</kbd>) to filter the tiles; <kbd>Enter</kbd> opens the first match. The home page has no figures on purpose: each module shows its own.
- **Module overview:** click a tile to open the module's page. It shows that module's key figures and work lists (for example low-stock products, recent stock movements, orders waiting for approval), followed by its menus as cards.
- **Sidebar (left):** *All modules* (back to the launcher), then your modules grouped under headings (People, Operations, …) with their menus underneath. The module you are in is open and the current page is highlighted. Click the arrow next to a module to open or fold it. Menus that are not built yet are greyed out with a **Soon** tag. Your **Employee directory** is in the menu under your name (bottom of the sidebar).
- **Badges:** a number next to a menu means documents are waiting for you (e.g. orders to approve, goods to receive, requisitions to issue). An amber number on *Stock on hand* is the count of low or out-of-stock products.
- **Find a menu:** type in the search box at the top of the sidebar, or press <kbd>/</kbd> on any page except the launcher. <kbd>Enter</kbd> opens the first match; <kbd>Esc</kbd> clears the search.
- **More room:** the button left of the page title shrinks the sidebar to icons; click it again to expand. The app remembers your choice.
- **Phone or tablet:** open the sidebar with the ☰ button.
- **Your name (bottom of the sidebar):** My profile, Change password, Log out.

### Working with lists
Every list (products, purchase orders, stock, …) works the same way:
- **Toolbar** at the top: search, filters and the button to create a new record.
- **Status tabs** (on document lists): click *Draft*, *Submitted*, *Approved* … to see only that status; the number shows how many there are.
- **Status badges:** green = done, amber = waiting or needs attention, red = refused or out of stock, blue = information, grey = draft, inactive or ended.
- **Sort:** click a column heading; click again to reverse.
- **Row menu (⋯):** extra actions for one row, such as *Edit* or *Deactivate*.
- **Footer:** "Showing 1–25 of 132", **Rows per page** (10, 25, 50 or 100) and the page numbers. Your search and filters are kept when you change page.
- **Confirmations:** final actions (deactivate, cancel, close, delete a draft) open a **Please confirm** pop-up first. Click **Confirm** to go ahead or **Go back** to stop.

## 3. Roles

| Role | What they can do |
|---|---|
| **Administrator** | Everything, including login accounts, roles and the full activity log |
| **Manager** | Products and suppliers, purchase and requisition approvals, stock value |
| **Inventory Staff** | Daily stock work: stock issue, adjustments, goods receipt, store issues |
| **HR Officer** | Employee records, departments, designations, employment status; their own store requisitions |
| **General Employee** | Employee directory, own profile and password, their own store requisitions |

Everyone can use the **Employee directory**. Anything a role is not given is refused by the server (default deny). The full permission table is in [doc 03](03-roles-and-permissions.md); Administrators can also see it in the app under **Administration → Permissions**.

The demo data has one or more accounts for every role, and three employees **without** a login (machine operator, driver, and a veterinary assistant on leave).

## 4. Administration — people and accounts

The Administration module separates two things:
- an **employee record** (HR data about a person: department, designation, line manager, contacts, employment status), kept by HR, and
- a **user account** (the login: Employee ID, password, role), kept by the Administrator.

Every user account belongs to an employee record with the same Employee ID. Not every employee needs a login.

### Employee directory (everyone)
**your name (bottom of the sidebar) → Employee directory**: search working employees by name, Employee ID, designation or department; filter by department. It shows work contacts only. People who have left are not listed.

### Add an employee (HR Officer, Administrator)
1. **Administration → HRM Employee Info → New employee**.
2. The next free Employee ID is suggested. Enter the name and, if known, department, designation, line manager ("Reports to"), email, phone and joining date.
3. Click **Add employee**. New employees start as **Active**.

Only active departments and designations can be chosen, and a line manager must still be working. Reporting lines cannot go round in a circle.

### Change employment status (HR Officer, Administrator)
Open the employee → **Employment status** → choose Active, On leave, Resigned or Terminated → **Update status** (confirm).
- **Resigned / Terminated:** the person's login is deactivated at once and cannot be reactivated while they have left. Their record stays (records are never deleted).
- **On leave:** nothing changes for the login; the directory shows "On leave".
- You cannot mark yourself as having left, and the last active Administrator cannot be marked as having left.

### Departments and designations (HR Officer, Administrator)
**Administration → HRM Employee Info → Departments** (or Designations) → **New department**. A department has a short code (e.g. `WH`), a name and optionally the department it belongs to. Use the ⋯ menu on a row to edit, see its employees, or deactivate it.
- A department with working employees or active sub-departments cannot be deactivated; neither can a designation that working employees still hold.
- A department cannot be placed under itself or one of its own sub-departments.

### Create a login account (Administrator)
- From an employee's page: **Create login** (the Employee ID, name and email are filled in from the HR record), or
- **Administration → Users → New account**. If no employee record exists for that Employee ID, a basic one is created automatically.

Then choose the **role**. Password: leave both boxes **empty** to use the default password, or type a password (at least 8 characters) twice. Click **Create account** and give the employee their Employee ID and password. The Employee ID cannot be changed later. A person who has resigned or been terminated cannot get a login.

### Find an account
**Users** → search by ID, name, email or department; filter by role or status.

### Change details or role
Open the account → **Edit** → change the fields → **Save changes**. Name and email changes are copied to the employee record (and the other way round). You cannot change your own role.

### Deactivate / reactivate
Open the account → **Deactivate** (confirm). The employee is logged out on their next click and cannot log in. **Reactivate** reverses it, unless the person has left. You cannot deactivate yourself, and the last active Administrator cannot be deactivated.

### Reset a password / unlock an account
Open the account → **Reset password** → leave the boxes empty for the default password or type a new password → **Set password**. This also unlocks a locked account.

### History
The account page shows recent account activity (created, role changed, logins, password resets…); the employee page shows recent HR changes (details, status).

### Roles & permissions (Administrator)
**Administration → Roles** shows each role with the people who have it; **Administration → Permissions** shows the full permission matrix exactly as the server enforces it.

## 5. Masters — products, categories and suppliers
Open **Dashboard → Masters**. Everyone can view; only **Administrators and Managers** can add, edit, deactivate or reactivate.

### Categories
- **Masters → Categories → New category**: enter a unique name (letter case does not matter).
- The list shows how many products each category has (active / total). Click a category name to see its products.
- A category can only be deactivated when none of its products are active.

### Products
1. **Masters → Products → New product**.
2. Enter a **SKU** (letters, digits, `-` and `_`; it is saved in capitals and must be unique), the name, category and unit.
3. Enter the cost price, selling price (in ৳) and the **reorder level**. The product shows as **Low stock** when the quantity on hand falls to this level.
4. Optionally choose a preferred supplier and add a description.
5. Click **Create product**.

Good to know:
- New products start with **0 in stock**. Stock quantities are changed only in the Inventory module (section 6), never by editing the product.
- Only active categories and suppliers can be chosen.
- If the selling price is lower than the cost price you see a warning, but the product is still saved.
- Inventory Staff do not see cost prices or stock value.
- Use the filters to find products by category, stock level (In stock / Low / Out) or status, and click a column title to sort.

### Suppliers
1. **Masters → Suppliers → New supplier**. The next free code (for example `SUP-007`) is filled in.
2. Enter the name (must be unique), contact person, phone, email and address.
3. The supplier page lists the products that use it as their preferred supplier.
4. Suppliers are **deactivated, never deleted**. A deactivated supplier can no longer be chosen for products.

### Demo data
A developer can load fictional demo data with `python manage.py seed_demo`.

## 6. Inventory — stock on hand, issues, adjustments, ledger
Open **Dashboard → Inventory**. All roles can use the Inventory module. Only Managers and Administrators see stock values.

### Stock on hand
- Shows every active product with its quantity, reorder level and status (**In stock**, **Low stock**, **Out of stock**).
- Click the summary cards to show only low or out-of-stock items. Choose "All statuses" to include inactive products.
- Each row has quick buttons: **Issue**, **Adjust** and **Ledger** (the movement history of that product).

### Direct stock issue (goods leaving the store without a requisition)
1. **Inventory → Direct stock issue** (or the Issue button on a product).
2. Choose the product. Only active products that have stock are listed, with their quantity on hand.
3. Enter the quantity (a whole number; never more than what is on hand).
4. Choose the reason (dispatch, internal use / production, or other). For **Other**, a note is required.
5. Click **Issue stock**. The message shows the movement number (e.g. `SM-000025`) and the new balance.

### Adjust stock (corrections)
Use **Inventory → Stock adjustments** for:

| Situation | Direction | Reason |
|---|---|---|
| First stock of a new product | Increase | Opening balance |
| Physical count found more | Increase | Stock count correction |
| Physical count found less | Decrease | Stock count correction |
| Goods damaged / expired | Decrease | Damaged / Expired |

- Stock can never go below zero.
- Inactive products can only be decreased (to clear remaining stock).
- **Nothing is ever edited or deleted.** If you made a mistake, record an opposite adjustment, e.g. decrease by 5 with reason "Stock count correction" and a note.

### Stock ledger
**Inventory → Stock ledger** lists every movement, newest first: reference, date, product, type, quantity (+/−), balance after, reason, note and who did it. Filter by product, type, reason and dates.

### Checking the stock (for developers / QA)
```
python manage.py check_stock_integrity
```
reports any product whose stock does not match its ledger.

## 7. Procurement — purchase orders and goods receipts
Open **Dashboard → Procurement**.

### Create a purchase order (any role)
1. **Procurement → Purchase orders → New purchase order**.
2. Choose an active supplier, the order date and (optionally) the expected delivery date.
3. Add one line per product with the quantity. Leave the unit cost empty to use the product's cost price. Use **Add line** for more products.
4. **Save draft**. You can still edit or delete a draft.
5. Open the PO and click **Submit for approval**. After submitting it cannot be edited.

### Approve or reject (Managers and Administrators)
- **Procurement → Approvals** lists submitted POs.
- **Approve**, or **Reject** with a reason. A Manager cannot approve an order they created themselves.
- A rejected PO shows the reason. Its creator can click **Reopen as draft**, correct it and submit again.

### Receive goods (any role)
1. **Procurement → Goods receipt** shows approved orders waiting to be received. Click **Receive**.
2. Enter the quantity that actually arrived for each line (0 if a product did not come). You cannot receive more than is outstanding.
3. Fill in the delivery details (challan number, vehicle, driver) and click **Post goods receipt**.
4. Stock goes up immediately. The PO becomes **Partially received** or **Received**.

### Cancel or close (Managers and Administrators)
- **Cancel**: only if nothing has been received yet (a reason is required).
- **Close short**: when part was received and the rest will not come.

Products and suppliers that are on an open purchase order cannot be deactivated until the order is received, closed or cancelled.

## 8. Store requisitions — ask the store for materials
Open **Dashboard → Inventory → Store requisitions**.

### Request (any employee with a login)
HR Officers and General Employees see only their own requisitions; the store sees all of them.

1. **New requisition**. Your department is filled in; add the purpose and, if needed, the date you need it by.
2. Add the items and quantities (the current store balance is shown for each item). **Save draft**, then **Submit for approval**.

### Approve (Managers and Administrators)
**Inventory → Requisition approvals** → open a requisition → **Approve** or **Reject** (with a reason). Managers cannot approve their own requests.

### Issue from the store (store staff)
1. **Inventory → Issue against requisition** lists approved requests.
2. Open one → **Issue items**. Quantities are suggested from what is in store; change them if needed.
3. **Post store issue**. Stock goes down and the requisition becomes **Partially issued** or **Issued**.
4. You cannot issue a requisition you requested yourself — another store employee must do it.

### Cancel or close
- The requester (or a Manager) can **cancel** a request before anything is issued.
- A Manager can **close** a partly issued request when the rest is no longer needed.

### Direct stock issue vs. requisition
Use a **requisition** when someone inside the company needs materials (it gives approval and a record of who asked). Use **Direct stock issue** for dispatches that do not need an internal request.

## 8a. Warehouses, transfers, putaway and damage (week 1)

### Warehouses (Administration → Warehouse)
Stock is kept **per warehouse**. Each warehouse is a *storage* warehouse or a *receiving area* (where deliveries wait to be checked and put away). One storage warehouse is the **default**: it is used whenever you do not choose one. All stock that existed before warehouses were introduced is in **WH-MAIN – Main Warehouse**.
- Administrators and Managers add and edit warehouses; making another warehouse the default moves the default to it.
- A warehouse cannot be deactivated while it holds stock or is the default.

### Where is the stock?
- **Stock on hand**: choose a warehouse in the filter to see only what is there.
- **Item page**: the *Stock by warehouse* table shows how much of the item is in each warehouse.
- **Stock Ledger inquiry**: every movement shows its warehouse and two balances: in that warehouse, and in total.
- Issue and adjustment forms have a **Warehouse** field (the default warehouse is preselected). You can never take more out of a warehouse than is in it.

### Goods receipts and putaway
A goods receipt (GRN) now asks **Receive into** — normally the receiving area. Then **Inventory → Stock putaway** shows what is waiting there; click **Put away** to move it into a storage warehouse (the lines are filled in for you).

### Stock transfer (Inventory → Stock Transfer)
**New transfer** → choose *From* and *To*, add items and quantities → **Save transfer**. Both warehouses are updated together, or not at all. The item totals do not change.

### Stock damage (Inventory → Stock damage)
**Report damage** → warehouse, item, quantity, *Damaged* or *Expired*, and what happened. By default a **Manager approves** the report; only then is the stock written off. The approver opens the report and clicks **Approve** or **Reject** (a reason is required). Nobody approves their own report (Administrators excepted).

### Approval policies (Administration → Approval Policies, Administrators)
Choose for *Stock damage* and *Stock transfer and putaway* whether approval is needed, which role approves, and from which value (৳). Without a policy the defaults apply: damage needs a Manager, transfers need no approval. Waiting documents show **Waiting for approval**; the stock moves only when they are posted.

## 8b. Master (week 1)
**Master → Item group** (top level, e.g. Feed, Day-old chicks, Medicine; each item category belongs to a group), **Banks** (bank and branch, routing number, SWIFT), **Terms & Conditions** (reusable texts for purchase and sales documents) and **Sales people** (an employee with a territory and monthly target). All of them work the same way: search, *Active / Inactive / All*, **New …**, and the ⋯ menu to edit or deactivate. Records are never deleted. Codes may be typed in any letter case; they are saved in capitals.

## 8b-2. Procurement documents (week 2)
- **Purchase requisition** → **New requisition**: department, purpose, the items and quantities (no prices). **Save draft**, then **Submit for approval**. A Manager (not you) approves or rejects it with a reason.
- **Comparative Statement**: approved requisitions are listed at the top — **Start statement**, then **Add quotation** for each supplier (every item must be priced). The table shows the suppliers side by side; the cheapest price per item and the cheapest total are marked.
- **Choose the supplier**: a Manager who did not prepare the statement picks a quotation. If it is not the cheapest, a justification is required. A **draft purchase order** is created at the quoted prices — submit and approve it as usual, then receive the goods (GRN).
- **Purchase Invoice**: receipts not invoiced yet are listed at the top (or use **Enter supplier invoice** on the GRN page). Enter the supplier's invoice number, dates and total; the total must equal what was received × the order price. **Record and post** posts the payable.
- **Supplier payments**: suppliers with open invoices are listed with what is owed — **Pay**, choose the bank or cash account and the amount for each invoice (never more than outstanding). The payment posts automatically.

## 8b-3. Sales (week 2)
- **Customers** (Sales → Customers): dealers, farmers and corporate buyers with their sales person and **credit limit**.
- **Sales price chart**: the price of each item from a date on. Orders always use the price valid on the order date — prices are not typed on orders.
- **Sales order - Feed** → **New feed order**: customer, date, warehouse and the items with quantities. **Save draft**, then **Submit for approval**. A Manager (not you) sees a **credit check** on the order and approves or rejects it; approval is refused if the customer would go over the credit limit.
- **Doc Booking** → **New booking**: customer, chick item, hatch date, number of chicks and any advance; the rate comes from the price chart for the hatch date.
- **Booking distribution** (Managers): when a hatch comes out, enter the item, hatch date and chicks available — they are allocated to the bookings in the order they were made. Confirmed bookings get a **Make order** button, which creates the DOC sales order.
- **Delivery Order**: approved orders are listed at the top — **Deliver**, enter the quantities and the vehicle / driver, then **Dispatch**. The goods leave stock at once.
- **Sales Invoice** (Managers): deliveries not invoiced yet are listed at the top — **Invoice**, choose the dates, **Issue and post**. On the invoice, **Receive payment** records a money receipt into a bank or cash account.
- **Sales report** (also under Reports): invoiced sales for a period by item, customer, sales person or feed / DOC, with CSV export.

## 8b-4. Transportation, distribution and IT support (week 3)
- **Transport registration / Vehicle type / Transport employee**: vehicles with the expiry dates of their four papers, vehicle types, and drivers / helpers (each an employee record; drivers with licence number and expiry).
- **Transport Schedule**: book a vehicle (and driver) for days outside distribution, e.g. a supplier pick-up. The page warns about papers and licences expiring within 30 days. A vehicle or driver already booked that day — or with expired papers / licence — is refused.
- **Transport expense / Transport rent** (Managers): fuel, tolls, repairs and papers per vehicle; rent for hired vehicles by period. Both post to the books at once.
- **Distribution Trips** → **New trip**: date, route and the dispatched delivery orders to carry. A Manager assigns the vehicle, driver and helper (**Vehicle Distribution** lists every trip still waiting). On the day, **Dispatch trip**; when it comes back, tick the deliveries that reached the customer, enter the distance and **Complete trip**. Ticked deliveries become *Delivered*; the others can go on another trip.
- **Trip bill** (Managers): for a completed trip, rate per km and other charges; posted at once.
- **IT Support → My tickets → New ticket**: describe the problem (never a password). You see only your own tickets, can comment, and close the ticket when IT has resolved it — or reopen it if the problem is still there. IT works the **Ticket desk**.
- **Reports**: Account report now has **Profit & loss** and **Balance sheet**; **Distribution report** (trips, deliveries, distance, cost); **Transport report** (cost per vehicle and papers expiring).

## 8c. Accounting (Administrators and Managers)
- **Charts Of Accounts**: the accounts by group. A built-in chart is created automatically (cash, bank, receivables, inventory, payables, goods received not invoiced, capital, sales, cost of goods sold, stock losses…). *Control* accounts are posted only by their documents. Account groups open from the chart page.
- **GL voucher** → **New voucher**: choose the type (journal, payment, receipt, contra), date and narration, then add lines; each line is either a debit or a credit, and the totals must be equal (the form shows the difference as you type). **Save draft**.
- **Posting**: a *different* person opens the draft and clicks **Post** — nobody posts their own voucher, not even an Administrator. A posted voucher cannot be changed; use **Reverse** (with a reason) to cancel it.
- **Automatic postings**: receipts, issues, damage, adjustments and opening stock post their value by themselves (source *Goods receipt* / *Stock*), so the Inventory account always equals the stock value at cost.
- **Journal List**, **Ledger** (one account with opening and running balance) and **Trial balance** (debits = credits) are under Accounting and **Reports → Account report**, with CSV export.

## 9. Reports and the activity log

Open **Reports** on the launcher (or the sidebar). Every report works the same way:
1. Choose the filters in the toolbar and click **Show**. Without filters, sensible defaults are used (for example the last 30 days).
2. The cards above the table show the totals for **all** matching rows, not just the page you are looking at.
3. **Export CSV** downloads every matching row (up to 50,000) as a file for Excel. Each export is recorded in the activity log.

| Report | Who | What it shows |
|---|---|---|
| **Low stock** | Administrators, Managers, Inventory Staff | Active products at or below their reorder level, and how many are needed to get back to it |
| **Stock movements** | Administrators, Managers, Inventory Staff | Every movement in a period (at most one year), with units in, units out and the net change |
| **Stock valuation** | Administrators, Managers | Stock on hand × cost price, per product, with the total and the largest category |
| **Purchase summary** | Administrators, Managers | Per supplier: number of orders, value ordered, value received and value still outstanding on open orders |
| **Master report** | Everyone in the operational roles | Item list (with group and category), supplier list, bank list |
| **Activity log** (under Administration) | Administrators, Managers | Who did what and when. Managers see business events; logins, password resets, role changes, user accounts and HR records are shown to Administrators only |

> Spreadsheet safety: text that a spreadsheet would treat as a formula (starting with `=`, `+`, `-` or `@`) is exported with a leading `'`, so opening a CSV can never run a formula. Numbers, including negative quantities, stay numbers.

## 10. API (for other programs)

Other programs, and Postman for testing, can use the REST API with a token. See the [API guide](12-api-guide.md).

