"""Load FICTIONAL demo data for development and the defence demo.

    python manage.py seed_demo

Safe to run more than once: existing records (matched by Employee ID, category name, supplier code
or SKU) are left unchanged, and stock is only added to products that have no movements yet.
All names, phone numbers and prices are invented.
"""

from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Department, Designation, Employee, Role, User
from apps.catalog.models import Category, Product, Unit
from apps.inventory.models import Reason
from apps.inventory.services import adjust_stock, issue_stock
from apps.purchasing import services as po_services
from apps.purchasing.models import PurchaseOrder
from apps.requisitions import services as sr_services
from apps.requisitions.models import StoreRequisition
from apps.suppliers.models import Supplier

# Fictional organisation (no real company data).
DEPARTMENTS = [
    # code, name, parent code
    ("ADM", "Administration", None),
    ("HR", "Human Resources", "ADM"),
    ("PROC", "Procurement", None),
    ("WH", "Warehouse", None),
    ("PROD", "Production", None),
    ("FARM", "Farm Support", None),
]
DESIGNATIONS = [
    "General Manager",
    "HR Officer",
    "Procurement Manager",
    "Store Keeper",
    "Inventory Assistant",
    "Production Supervisor",
    "Machine Operator",
    "Driver",
    "Veterinary Assistant",
]
EMPLOYEES = [
    # employee_id, full name, department, designation, reports to, phone, login role (None = no login), status
    ("PG-0002", "Nusrat Jahan", "PROC", "Procurement Manager", "PG-0001", "+880 1700-000002", Role.MANAGER, "ACTIVE"),
    ("PG-0003", "Tanvir Hasan", "WH", "Store Keeper", "PG-0002", "+880 1700-000003", Role.STAFF, "ACTIVE"),
    ("PG-0004", "Farhana Akter", "WH", "Inventory Assistant", "PG-0003", "+880 1700-000004", Role.STAFF, "ACTIVE"),
    ("PG-0005", "Sadia Rahman", "HR", "HR Officer", "PG-0001", "+880 1700-000005", Role.HR_OFFICER, "ACTIVE"),
    (
        "PG-0006",
        "Mahmud Karim",
        "PROD",
        "Production Supervisor",
        "PG-0001",
        "+880 1700-000006",
        Role.EMPLOYEE,
        "ACTIVE",
    ),
    ("PG-0007", "Abdul Malek", "PROD", "Machine Operator", "PG-0006", "+880 1700-000007", None, "ACTIVE"),
    ("PG-0008", "Jamal Uddin", "ADM", "Driver", "PG-0001", "+880 1700-000008", None, "ACTIVE"),
    ("PG-0009", "Rina Begum", "FARM", "Veterinary Assistant", "PG-0001", "+880 1700-000009", None, "ON_LEAVE"),
]

CATEGORIES = [
    ("Raw Materials", "Grains and protein sources used in feed production"),
    ("Feed Additives", "Vitamins, minerals and premixes"),
    ("Packaging", "Bags, threads and labels"),
    ("Veterinary Supplies", "Medicines and vaccines for farms"),
    ("Spare Parts", "Machine parts for the feed mill"),
    ("Office Supplies", "Stationery and printer consumables"),
]

SUPPLIERS = [
    # code, name, contact, phone, email, address
    (
        "SUP-001",
        "Green Valley Agro Traders",
        "Rafiqul Islam",
        "+880 1711-000101",
        "sales@greenvalley.example",
        "Plot 12, Agro Market, Bogura",
    ),
    (
        "SUP-002",
        "Delta Grain Suppliers",
        "Shirin Sultana",
        "+880 1811-000202",
        "orders@deltagrain.example",
        "Warehouse Road, Khulna",
    ),
    (
        "SUP-003",
        "Sunrise Feed Ingredients",
        "Mahmud Hossain",
        "+880 1911-000303",
        "info@sunrisefeed.example",
        "Industrial Area, Gazipur",
    ),
    (
        "SUP-004",
        "Bengal Pack Industries",
        "Kamal Uddin",
        "+880 1611-000404",
        "bengalpack@example.com",
        "BSCIC Estate, Narayanganj",
    ),
    (
        "SUP-005",
        "VetCare Distributors",
        "Dr. Ayesha Rahman",
        "+880 1511-000505",
        "vetcare@example.com",
        "Mirpur 10, Dhaka",
    ),
    (
        "SUP-006",
        "MillTech Engineering",
        "Jahid Ahmed",
        "+880 1311-000606",
        "service@milltech.example",
        "Tongi, Gazipur",
    ),
]

PRODUCTS = [
    # sku, name, category, unit, cost, price, reorder, supplier code
    ("RM-MAIZE-01", "Yellow Maize", "Raw Materials", Unit.KG, "32.50", "36.00", 5000, "SUP-002"),
    ("RM-SBM-01", "Soybean Meal", "Raw Materials", Unit.KG, "58.00", "63.00", 3000, "SUP-003"),
    ("RM-RICEPOL-01", "Rice Polish", "Raw Materials", Unit.KG, "24.00", "27.50", 2000, "SUP-001"),
    ("RM-FISHMEAL-01", "Fish Meal (55% protein)", "Raw Materials", Unit.KG, "95.00", "104.00", 1000, "SUP-003"),
    ("RM-WHEATBRAN-01", "Wheat Bran", "Raw Materials", Unit.KG, "30.00", "33.00", 1500, "SUP-001"),
    ("FA-DCP-01", "DCP (Dicalcium Phosphate)", "Feed Additives", Unit.BAG, "2450.00", "2700.00", 40, "SUP-003"),
    ("FA-PREMIX-BR", "Broiler Vitamin Premix", "Feed Additives", Unit.KG, "410.00", "455.00", 200, "SUP-003"),
    ("FA-SALT-01", "Feed Grade Salt", "Feed Additives", Unit.BAG, "650.00", "720.00", 30, "SUP-001"),
    ("PK-BAG-50", "PP Woven Bag 50 kg", "Packaging", Unit.PCS, "18.00", "21.00", 10000, "SUP-004"),
    ("PK-BAG-25", "PP Woven Bag 25 kg", "Packaging", Unit.PCS, "12.50", "15.00", 8000, "SUP-004"),
    ("PK-THREAD-01", "Bag Stitching Thread", "Packaging", Unit.PCS, "85.00", "95.00", 100, "SUP-004"),
    (
        "VS-ND-VAC",
        "Newcastle Disease Vaccine (1000 doses)",
        "Veterinary Supplies",
        Unit.PACK,
        "520.00",
        "600.00",
        50,
        "SUP-005",
    ),
    ("VS-ELECTRO-01", "Electrolyte Powder 1 kg", "Veterinary Supplies", Unit.PACK, "180.00", "210.00", 60, "SUP-005"),
    ("SP-HAMMER-01", "Hammer Mill Beater", "Spare Parts", Unit.PCS, "1350.00", "1500.00", 20, "SUP-006"),
    ("SP-DIE-4MM", "Pellet Mill Die 4 mm", "Spare Parts", Unit.PCS, "78000.00", "82000.00", 1, "SUP-006"),
    ("OS-A4-PAPER", "A4 Paper (500 sheets)", "Office Supplies", Unit.PACK, "480.00", "520.00", 20, None),
]


# Opening stock per SKU (via the ledger, reason "Opening balance"), chosen so the demo shows a mix of
# In stock / Low stock / Out of stock. SKUs not listed stay at 0 (out of stock).
OPENING_STOCK = {
    "RM-MAIZE-01": 18000,
    "RM-SBM-01": 3500,
    "RM-RICEPOL-01": 2600,
    "RM-WHEATBRAN-01": 1200,
    "FA-DCP-01": 55,
    "FA-PREMIX-BR": 260,
    "FA-SALT-01": 25,
    "PK-BAG-50": 15000,
    "PK-BAG-25": 9000,
    "PK-THREAD-01": 140,
    "VS-ND-VAC": 45,
    "VS-ELECTRO-01": 120,
    "SP-HAMMER-01": 24,
    "SP-DIE-4MM": 2,
    "OS-A4-PAPER": 30,
}
# A few everyday movements after the opening balance: (sku, kind, quantity, reason, note)
DEMO_MOVEMENTS = [
    ("RM-MAIZE-01", "ISSUE", 4500, Reason.INTERNAL_USE, "Production batch B-101"),
    ("RM-SBM-01", "ISSUE", 900, Reason.INTERNAL_USE, "Production batch B-101"),
    ("PK-BAG-50", "ISSUE", 2000, Reason.INTERNAL_USE, "Bagging line 1"),
    ("FA-DCP-01", "ISSUE", 20, Reason.INTERNAL_USE, "Production batch B-102"),
    ("VS-ELECTRO-01", "OUT", 4, Reason.DAMAGED, "Packs torn during unloading"),
    ("OS-A4-PAPER", "OUT", 2, Reason.COUNT_CORRECTION, "Monthly count sheet MC-11"),
]


# Demo purchase orders: (created by, supplier, [(sku, qty, unit cost)], steps)
# steps: "submit", ("approve", by), ("reject", by, reason), ("receive", by, {sku: qty})
DEMO_POS = [
    (
        "PG-0003",
        "SUP-003",
        [("RM-SBM-01", 5000, "57.50"), ("RM-FISHMEAL-01", 2000, "94.00")],
        ["submit", ("approve", "PG-0002"), ("receive", "PG-0003", {"RM-SBM-01": 5000, "RM-FISHMEAL-01": 1200})],
    ),
    (
        "PG-0002",
        "SUP-004",
        [("PK-BAG-50", 20000, "17.80"), ("PK-THREAD-01", 200, "84.00")],
        ["submit", ("approve", "PG-0001"), ("receive", "PG-0004", {"PK-BAG-50": 20000, "PK-THREAD-01": 200})],
    ),
    ("PG-0003", "SUP-002", [("RM-MAIZE-01", 10000, "32.00")], ["submit"]),
    (
        "PG-0004",
        "SUP-003",
        [("FA-DCP-01", 50, "2600.00")],
        ["submit", ("reject", "PG-0002", "Price is higher than last order. Ask the supplier for a new quotation.")],
    ),
    (
        "PG-0003",
        "SUP-001",
        [("FA-SALT-01", 40, "640.00"), ("RM-WHEATBRAN-01", 2000, "29.50")],
        ["submit", ("approve", "PG-0002")],
    ),
    ("PG-0002", "SUP-005", [("VS-ND-VAC", 60, "515.00")], []),
]


# Demo store requisitions: (requested by, department, purpose, [(sku, qty)], steps)
# steps: "submit", ("approve", by), ("issue", by, {sku: qty})
DEMO_REQUISITIONS = [
    (
        "PG-0003",
        "Production",
        "Production batch B-110",
        [("RM-MAIZE-01", 3000), ("RM-SBM-01", 800)],
        ["submit", ("approve", "PG-0002"), ("issue", "PG-0004", {"RM-MAIZE-01": 3000, "RM-SBM-01": 800})],
    ),
    (
        "PG-0004",
        "Maintenance",
        "Hammer mill repair",
        [("SP-HAMMER-01", 4)],
        ["submit", ("approve", "PG-0002"), ("issue", "PG-0003", {"SP-HAMMER-01": 2})],
    ),
    ("PG-0003", "Packaging", "Bagging line 2, next week", [("PK-BAG-50", 5000)], ["submit"]),
    ("PG-0002", "Administration", "Office stationery", [("OS-A4-PAPER", 10)], ["submit", ("approve", "PG-0001")]),
    ("PG-0004", "Farm support", "Vaccination round, north farms", [("VS-ND-VAC", 10)], []),
]


class Command(BaseCommand):
    help = "Load fictional demo data (employees, categories, suppliers, products). Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Allow running when DEBUG is False.")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("DEBUG is off. Use --force if you really want to load demo data here.")

        admin = User.objects.filter(role=Role.ADMIN, is_active=True).order_by("pk").first()
        if admin is None:
            raise CommandError("Create the first Administrator before loading demo data.")

        created = {"employees": 0, "categories": 0, "suppliers": 0, "products": 0}

        departments = {}
        for code, name, parent in DEPARTMENTS:
            departments[code] = (
                Department.objects.filter(code=code).first()
                or Department.objects.filter(name__iexact=name).first()
                or Department.objects.create(code=code, name=name, parent=departments.get(parent))
            )
        designations = {
            title: Designation.objects.filter(title__iexact=title).first() or Designation.objects.create(title=title)
            for title in DESIGNATIONS
        }

        # The first Administrator's HR record (created with their account).
        admin_record = (
            admin.employee_record
            or Employee.objects.get_or_create(employee_id=admin.employee_id, defaults={"full_name": admin.full_name})[0]
        )
        if admin.employee_record_id is None:
            User.objects.filter(pk=admin.pk).update(employee_record=admin_record)
        if admin_record.department_id is None:
            admin_record.department = departments["ADM"]
            admin_record.designation = designations["General Manager"]
            admin_record.save()
        records = {"PG-0001": admin_record, admin.employee_id: admin_record}

        for employee_id, name, dept, title, manager, phone, role, status in EMPLOYEES:
            record, was_created = Employee.objects.get_or_create(
                employee_id=employee_id,
                defaults={
                    "full_name": name,
                    "department": departments[dept],
                    "designation": designations[title],
                    "reports_to": records.get(manager),
                    "phone": phone,
                    "status": status,
                },
            )
            if not was_created:  # older demo data: fill in HR details that are still empty
                record.department = record.department or departments[dept]
                record.designation = record.designation or designations[title]
                record.reports_to = record.reports_to or records.get(manager)
                record.phone = record.phone or phone
                record.save()
            records[employee_id] = record
            if role and record.account is None:
                User.objects.create_user(
                    employee_id=employee_id,
                    password=settings.DEFAULT_EMPLOYEE_PASSWORD,
                    full_name=name,
                    role=role,
                    employee_record=record,
                )
                created["employees"] += 1

        categories = {}
        for name, description in CATEGORIES:
            categories[name], was_created = Category.objects.get_or_create(
                name=name, defaults={"description": description}
            )
            created["categories"] += was_created

        suppliers = {}
        for code, name, contact, phone, email, address in SUPPLIERS:
            suppliers[code], was_created = Supplier.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "contact_person": contact,
                    "phone": phone,
                    "email": email,
                    "address": address,
                    "created_by": admin,
                },
            )
            created["suppliers"] += was_created

        for sku, name, category, unit, cost, price, reorder, supplier_code in PRODUCTS:
            _, was_created = Product.objects.get_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category": categories[category],
                    "unit": unit,
                    "cost_price": Decimal(cost),
                    "selling_price": Decimal(price),
                    "reorder_level": reorder,
                    "preferred_supplier": suppliers.get(supplier_code),
                    "created_by": admin,
                },
            )
            created["products"] += was_created

        created["stock movements"] = 0
        for product in Product.objects.filter(sku__in=OPENING_STOCK, movements__isnull=True):
            adjust_stock(
                actor=admin,
                product=product,
                direction="IN",
                quantity=OPENING_STOCK[product.sku],
                reason=Reason.OPENING_BALANCE,
                note="Demo opening balance",
            )
            created["stock movements"] += 1
            for sku, kind, quantity, reason, note in DEMO_MOVEMENTS:
                if sku != product.sku:
                    continue
                if kind == "ISSUE":
                    issue_stock(actor=admin, product=product, quantity=quantity, reason=reason, note=note)
                else:
                    adjust_stock(
                        actor=admin, product=product, direction=kind, quantity=quantity, reason=reason, note=note
                    )
                created["stock movements"] += 1

        created["purchase orders"] = 0
        if not PurchaseOrder.objects.exists():
            users = {u.employee_id: u for u in User.objects.filter(employee_id__startswith="PG-")}
            users.setdefault("PG-0001", admin)  # the first Administrator, whatever their Employee ID
            products = {p.sku: p for p in Product.objects.all()}
            today = timezone.localdate()
            for creator, supplier_code, lines, steps in DEMO_POS:
                po = po_services.create_po(
                    actor=users[creator],
                    supplier=suppliers[supplier_code],
                    order_date=today,
                    lines=[{"product": products[sku], "quantity": q, "unit_cost": Decimal(c)} for sku, q, c in lines],
                    notes="Demo purchase order",
                )
                for step in steps:
                    if step == "submit":
                        po_services.submit_po(actor=users[creator], po=po)
                    elif step[0] == "approve":
                        po_services.approve_po(actor=users[step[1]], po=po)
                    elif step[0] == "reject":
                        po_services.reject_po(actor=users[step[1]], po=po, reason=step[2])
                    elif step[0] == "receive":
                        po.refresh_from_db()
                        qty = {line.pk: step[2].get(line.product.sku, 0) for line in po.lines.select_related("product")}
                        po_services.receive_goods(
                            actor=users[step[1]],
                            po=po,
                            quantities=qty,
                            received_date=today,
                            delivery_challan_no="DC-DEMO",
                            vehicle_no="DHAKA METRO-TA 11-0000",
                        )
                created["purchase orders"] += 1

        created["requisitions"] = 0
        if not StoreRequisition.objects.exists():
            users = {u.employee_id: u for u in User.objects.filter(employee_id__startswith="PG-")}
            users.setdefault("PG-0001", admin)
            products = {p.sku: p for p in Product.objects.all()}
            today = timezone.localdate()
            for requester, department, purpose, items, steps in DEMO_REQUISITIONS:
                sr = sr_services.create_requisition(
                    actor=users[requester],
                    department=department,
                    purpose=purpose,
                    lines=[{"product": products[sku], "quantity": q} for sku, q in items],
                )
                for step in steps:
                    if step == "submit":
                        sr_services.submit_requisition(actor=users[requester], sr=sr)
                    elif step[0] == "approve":
                        sr_services.approve_requisition(actor=users[step[1]], sr=sr)
                    elif step[0] == "issue":
                        qty = {line.pk: step[2].get(line.product.sku, 0) for line in sr.lines.select_related("product")}
                        sr_services.issue_against_requisition(
                            actor=users[step[1]], sr=sr, quantities=qty, issued_date=today
                        )
                created["requisitions"] += 1

        created.update(self._seed_week1(admin))
        created.update(self._seed_accounting(admin))
        created.update(self._seed_procurement(admin))
        created.update(self._seed_sales(admin))
        created.update(self._seed_transport(admin))
        created.update(self._seed_distribution(admin))

        summary = ", ".join(f"{count} {name}" for name, count in created.items())
        self.stdout.write(self.style.SUCCESS(f"Demo data loaded: {summary} created."))
        if created["employees"]:
            self.stdout.write(f"New demo employees use the default password ({settings.DEFAULT_EMPLOYEE_PASSWORD}).")

    # --- Week 1 of the structure plan: warehouses, item groups, banks, terms, sales people -------------

    def _seed_week1(self, admin) -> dict:
        """Fictional data for the week-1 screens. Added after the orders and requisitions above, so those
        flows behave exactly as before (everything in the Main Warehouse)."""
        from apps.catalog.models import ItemGroup
        from apps.inventory.models import StockBalance, StockDamage, StockTransfer, Warehouse, WarehouseKind
        from apps.inventory.services import create_transfer, default_warehouse, report_damage
        from apps.masterdata.models import Bank, SalesPerson, TermsAndConditions

        created = {"warehouses": 0, "item groups": 0, "banks": 0}
        main = default_warehouse()
        records = {e.employee_id: e for e in Employee.objects.all()}
        for code, name, kind, location, in_charge in [
            ("RCV-01", "Receiving Area", WarehouseKind.RECEIVING, "Gate 1, head office", "PG-0003"),
            ("WH-FEED", "Feed Mill Store", WarehouseKind.STORAGE, "Feed mill, Bogura", "PG-0004"),
            ("WH-HATCH", "Hatchery Store", WarehouseKind.STORAGE, "Hatchery, Gazipur", "PG-0006"),
        ]:
            _, was_created = Warehouse.objects.get_or_create(
                code=code,
                defaults={"name": name, "kind": kind, "location": location, "in_charge": records.get(in_charge)},
            )
            created["warehouses"] += was_created
        if main.in_charge_id is None and records.get("PG-0003"):
            Warehouse.objects.filter(pk=main.pk).update(in_charge=records["PG-0003"])

        groups = {}
        for code, name, description in [
            ("FEED", "Feed & raw materials", "Grains, protein meals and feed additives"),
            ("DOC", "Day-old chicks", "Broiler and layer chicks from the hatchery"),
            ("MED", "Medicine & vaccines", "Veterinary medicines and vaccines"),
            ("PACK", "Packaging", "Bags, threads and labels"),
            ("MRO", "Spares & office", "Machine spare parts and office supplies"),
        ]:
            groups[code], was_created = ItemGroup.objects.get_or_create(
                code=code, defaults={"name": name, "description": description}
            )
            created["item groups"] += was_created
        for category, group in [
            ("Raw Materials", "FEED"),
            ("Feed Additives", "FEED"),
            ("Packaging", "PACK"),
            ("Veterinary Supplies", "MED"),
            ("Spare Parts", "MRO"),
            ("Office Supplies", "MRO"),
        ]:
            Category.objects.filter(name=category, item_group__isnull=True).update(item_group=groups[group])

        for code, name, branch, routing in [
            ("DBBL-MTJ", "Dutch-Bangla Bank PLC", "Motijheel", "090274472"),
            ("SBL-BOG", "Sonali Bank PLC", "Bogura Corporate", "200100118"),
            ("BRAC-GUL", "BRAC Bank PLC", "Gulshan", "060261726"),
        ]:
            _, was_created = Bank.objects.get_or_create(
                code=code, defaults={"name": name, "branch": branch, "routing_number": routing}
            )
            created["banks"] += was_created
        for title, use, body in [
            (
                "Standard purchase terms",
                "PURCHASE",
                "1. Deliver to the receiving area within the agreed date.\n"
                "2. Goods are checked on arrival; damaged goods are returned.\n"
                "3. Payment within 30 days of a correct invoice.",
            ),
            (
                "Standard sales terms",
                "SALES",
                "1. Prices include delivery to the dealer point.\n"
                "2. Payment as per the agreed credit limit.\n"
                "3. Day-old chicks are not returnable after delivery.",
            ),
        ]:
            TermsAndConditions.objects.get_or_create(title=title, defaults={"applies_to": use, "body": body})
        for employee_id, territory, target in [
            ("PG-0002", "Bogura & Rajshahi", "2500000.00"),
            ("PG-0006", "Gazipur & Dhaka", "1800000.00"),
        ]:
            if records.get(employee_id):
                SalesPerson.objects.get_or_create(
                    employee=records[employee_id], defaults={"territory": territory, "monthly_target": target}
                )

        # One posted transfer and one damage report waiting for approval, from what is in the Main Warehouse.
        users = {u.employee_id: u for u in User.objects.filter(employee_id__in=["PG-0003", "PG-0004"])}
        feed_store = Warehouse.objects.get(code="WH-FEED")
        if not StockTransfer.objects.exists() and users.get("PG-0003"):
            movable = (
                StockBalance.objects.filter(warehouse=main, quantity__gte=200, product__category__name="Raw Materials")
                .select_related("product")
                .first()
            )
            if movable:
                create_transfer(
                    actor=users["PG-0003"],
                    kind="TRANSFER",
                    from_warehouse=main,
                    to_warehouse=feed_store,
                    lines=[{"product": movable.product, "quantity": 100}],
                    reference="Feed mill weekly stock",
                    note="Demo transfer",
                )
        if not StockDamage.objects.exists() and users.get("PG-0004"):
            damaged = (
                StockBalance.objects.filter(warehouse=main, quantity__gte=10, product__category__name="Packaging")
                .select_related("product")
                .first()
            )
            if damaged:
                report_damage(
                    actor=users["PG-0004"],
                    warehouse=main,
                    product=damaged.product,
                    quantity=5,
                    reason="DAMAGED",
                    note="Bags torn by a forklift during unloading (demo)",
                )
        return created

    # --- Week 2: accounting -----------------------------------------------------------------------

    def _seed_accounting(self, admin) -> dict:
        """Chart of accounts, bank account types, a bank account, the opening inventory value and one
        draft voucher waiting for a second person (maker-checker demo). All fictional."""
        from decimal import Decimal

        from django.db.models import DecimalField, ExpressionWrapper, F, Sum

        from apps.accounting import services as gl
        from apps.accounting.models import Account, AccountGroup, BankAccountType, Voucher, VoucherLine, VoucherType
        from apps.masterdata.models import Bank

        gl.ensure_chart()
        created = {"vouchers": 0}
        current, _ = BankAccountType.objects.get_or_create(code="CURRENT", defaults={"name": "Current account"})
        BankAccountType.objects.get_or_create(code="SAVINGS", defaults={"name": "Savings account"})
        bank = Bank.objects.filter(code="DBBL-MTJ").first()
        Account.objects.get_or_create(
            code="1130",
            defaults={
                "name": "Dutch-Bangla Bank — current account",
                "group": AccountGroup.objects.get(code="1000"),
                "is_bank": True,
                "bank": bank,
                "bank_account_type": current,
                "account_number": "1071100012345",
            },
        )

        # Stock recorded before accounting existed: bring its value into the books once.
        inventory = gl.account(gl.INVENTORY)
        if not VoucherLine.objects.filter(account=inventory).exists():
            value = ExpressionWrapper(F("quantity_on_hand") * F("cost_price"), output_field=DecimalField())
            total = Product.objects.aggregate(v=Sum(value))["v"] or Decimal("0")
            if total:
                gl.post_system_voucher(
                    actor=admin,
                    source="STOCK",
                    source_ref="OPENING",
                    narration="Opening inventory value (stock recorded before accounting started)",
                    lines=[
                        (gl.INVENTORY, total, 0, "Opening stock at cost"),
                        (gl.CAPITAL, 0, total, "Opening stock at cost"),
                    ],
                )
                created["vouchers"] += 1

        maker = User.objects.filter(employee_id="PG-0002").first()
        if maker and not Voucher.objects.filter(source="MANUAL").exists():
            gl.create_voucher(
                actor=maker,
                voucher_type=VoucherType.objects.get(code="JV"),
                voucher_date=timezone.localdate(),
                narration="Petty cash withdrawn from the bank (demo, waiting to be posted)",
                lines=[
                    {"account": gl.account(gl.CASH), "debit": Decimal("15000"), "description": "Petty cash"},
                    {
                        "account": Account.objects.get(code="1130"),
                        "credit": Decimal("15000"),
                        "description": "Cheque 004512",
                    },
                ],
            )
            created["vouchers"] += 1
        return created

    # --- Week 2: procurement documents ------------------------------------------------------------

    def _seed_procurement(self, admin) -> dict:
        """One requisition taken through a comparative statement to a draft PO, one waiting for approval,
        supplier invoices for the received GRNs and one part payment. Runs once; all fictional."""
        from datetime import timedelta
        from decimal import Decimal

        from apps.accounting.models import Account
        from apps.purchasing import procurement as svc
        from apps.purchasing.models import GoodsReceipt, PurchaseRequisition
        from apps.suppliers.models import Supplier

        created = {"purchase requisitions": 0, "purchase invoices": 0, "supplier payments": 0}
        users = {u.employee_id: u for u in User.objects.filter(employee_id__in=["PG-0001", "PG-0002", "PG-0003"])}
        if len(users) < 3:
            return created
        manager, store = users["PG-0002"], users["PG-0003"]
        products = {p.sku: p for p in Product.objects.filter(sku__in=["RM-SBM-01", "RM-FISHMEAL-01", "RM-RICEPOL-01"])}
        suppliers = {s.code: s for s in Supplier.objects.filter(code__in=["SUP-001", "SUP-003", "SUP-004"])}
        today = timezone.localdate()
        if len(products) == 3 and len(suppliers) == 3 and not PurchaseRequisition.objects.exists():
            pr = svc.create_requisition(
                actor=store,
                department="Feed mill",
                purpose="Protein for the December broiler feed run",
                needed_by=today + timedelta(days=14),
                lines=[
                    {"product": products["RM-SBM-01"], "quantity": 2000},
                    {"product": products["RM-FISHMEAL-01"], "quantity": 500},
                ],
            )
            svc.submit_requisition(actor=store, pr=pr)
            svc.approve_requisition(actor=manager, pr=pr)
            cs = svc.create_statement(actor=store, pr=pr)
            lines = list(pr.lines.select_related("product").order_by("id"))
            quotes = []
            for code, prices, ref, days in (
                ("SUP-003", ("57.50", "94.00"), "Q-1187", 5),
                ("SUP-001", ("56.80", "96.50"), "BR/Q/224", 9),
                ("SUP-004", ("58.20", "93.00"), "MQ-55", 3),
            ):
                quotes.append(
                    svc.add_quotation(
                        actor=store,
                        cs=cs,
                        supplier=suppliers[code],
                        prices={line.pk: Decimal(p) for line, p in zip(lines, prices, strict=True)},
                        reference=ref,
                        delivery_days=days,
                    )
                )
            cheapest = min(quotes, key=lambda q: q.total)
            svc.choose_quotation(actor=manager, cs=cs, quotation=cheapest)
            pr2 = svc.create_requisition(
                actor=store,
                department="Feed mill",
                purpose="Rice polish top-up",
                lines=[{"product": products["RM-RICEPOL-01"], "quantity": 1500}],
            )
            svc.submit_requisition(actor=store, pr=pr2)
            created["purchase requisitions"] += 2

        # Receive the chosen order, so there is a receipt posted through accounting to invoice.
        # (GRNs from before accounting started are already in the opening balance and are not invoiced.)
        from apps.purchasing import services as po_services
        from apps.purchasing.models import ComparativeStatement, POStatus

        cs = ComparativeStatement.objects.filter(purchase_order__isnull=False).select_related("purchase_order").first()
        order = cs.purchase_order if cs else None
        if order and order.status == POStatus.DRAFT:
            po_services.submit_po(actor=manager, po=order)
            po_services.approve_po(actor=admin, po=order)
            order.refresh_from_db()
            po_services.receive_goods(
                actor=store,
                po=order,
                quantities={line.pk: line.quantity_ordered for line in order.lines.all()},
                received_date=today,
                delivery_challan_no="DC-88120",
                vehicle_no="DHAKA METRO-TA 11-2044",
            )
        invoices = []
        receipts = GoodsReceipt.objects.filter(purchase_order=order, invoice__isnull=True) if order else []
        for n, receipt in enumerate(receipts, start=1):
            invoices.append(
                svc.create_invoice(
                    actor=manager,
                    receipt=receipt,
                    supplier_invoice_no=f"BILL-{receipt.received_date:%y%m}-{n:03d}",
                    invoice_date=receipt.received_date,
                    due_date=receipt.received_date + timedelta(days=30),
                )
            )
            created["purchase invoices"] += 1
        bank = Account.objects.filter(code="1130").first()
        if invoices and bank:
            first = invoices[0]
            svc.pay_supplier(
                actor=manager,
                supplier=first.supplier,
                bank_account=bank,
                payment_date=today,
                allocations={first.pk: (first.amount / 2).quantize(Decimal("0.01"))},
                reference="CHQ-004613",
            )
            created["supplier payments"] += 1
        return created

    # --- Week 2: sales ---------------------------------------------------------------------------------

    def _seed_sales(self, admin) -> dict:
        """Finished feed and chick items, the price chart, fictional customers, one feed sale taken through
        delivery, invoice and part payment, one order waiting for approval and open DOC bookings. Runs once."""
        from datetime import timedelta

        from apps.accounting.models import Account
        from apps.catalog.models import ItemGroup
        from apps.masterdata.models import SalesPerson
        from apps.sales import services as sales
        from apps.sales.models import Customer, SalesPrice

        created = {"customers": 0, "sales orders": 0, "DOC bookings": 0}
        if Customer.objects.exists():
            return created
        users = {u.employee_id: u for u in User.objects.filter(employee_id__in=["PG-0002", "PG-0003"])}
        if len(users) < 2:
            return created
        manager, store = users["PG-0002"], users["PG-0003"]
        today = timezone.localdate()
        month_start = today.replace(day=1)

        feed_group = ItemGroup.objects.filter(code="FEED").first()
        doc_group = ItemGroup.objects.filter(code="DOC").first()
        feed_cat, _ = Category.objects.get_or_create(name="Finished Feed", defaults={"item_group": feed_group})
        chick_cat, _ = Category.objects.get_or_create(name="Day-old Chicks", defaults={"item_group": doc_group})
        items = {}
        for sku, name, cat, unit, cost, price, opening in [
            ("FF-BR-STARTER", "Broiler Starter Feed 50 kg", feed_cat, Unit.BAG, "2950.00", "3300.00", 400),
            ("FF-BR-GROWER", "Broiler Grower Feed 50 kg", feed_cat, Unit.BAG, "2850.00", "3200.00", 350),
            ("FF-LY-LAYER", "Layer Feed 50 kg", feed_cat, Unit.BAG, "2700.00", "3050.00", 300),
            ("DOC-BROILER", "Broiler Day-old Chick", chick_cat, Unit.PCS, "38.00", "55.00", 12000),
            ("DOC-LAYER", "Layer Day-old Chick", chick_cat, Unit.PCS, "52.00", "75.00", 4000),
        ]:
            product, was_created = Product.objects.get_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category": cat,
                    "unit": unit,
                    "cost_price": Decimal(cost),
                    "selling_price": Decimal(price),
                    "reorder_level": opening // 4,
                    "created_by": admin,
                },
            )
            if was_created:
                adjust_stock(
                    actor=admin,
                    product=product,
                    direction="IN",
                    quantity=opening,
                    reason=Reason.OPENING_BALANCE,
                    note="Opening stock (demo)",
                )
            items[sku] = product
            SalesPrice.objects.get_or_create(
                product=product,
                effective_from=month_start,
                defaults={"price": Decimal(price), "note": "Price list for the month"},
            )
        SalesPrice.objects.get_or_create(
            product=items["DOC-BROILER"],
            effective_from=today + timedelta(days=5),
            defaults={"price": Decimal("58.00"), "note": "Winter demand"},
        )

        people = {sp.employee.employee_id: sp for sp in SalesPerson.objects.select_related("employee")}
        customers = {}
        for code, name, kind, phone, address, person, limit in [
            (
                "CUS-001",
                "Rahman Poultry & Feed Traders",
                "DEALER",
                "+880 1711-100001",
                "Sherpur Road, Bogura",
                "PG-0002",
                "1500000",
            ),
            (
                "CUS-002",
                "Karim Agro Dealers",
                "DEALER",
                "+880 1711-100002",
                "Natore Sadar, Natore",
                "PG-0002",
                "800000",
            ),
            (
                "CUS-003",
                "Green Field Broiler Farm",
                "FARMER",
                "+880 1711-100003",
                "Kaliakair, Gazipur",
                "PG-0006",
                "300000",
            ),
            ("CUS-004", "Sunrise Layer Farm", "FARMER", "+880 1711-100004", "Savar, Dhaka", "PG-0006", "250000"),
            (
                "CUS-005",
                "Northern Hatchery Supplies Ltd.",
                "CORPORATE",
                "+880 1711-100005",
                "Rangpur Sadar, Rangpur",
                None,
                "50000",
            ),
        ]:
            customers[code] = Customer.objects.create(
                code=code,
                name=name,
                customer_type=kind,
                phone=phone,
                address=address,
                sales_person=people.get(person),
                credit_limit=Decimal(limit),
            )
            created["customers"] += 1

        # A feed sale taken all the way: order, approval, delivery, invoice, part payment.
        order = sales.create_feed_order(
            actor=store,
            customer=customers["CUS-001"],
            order_date=today,
            lines=[
                {"product": items["FF-BR-STARTER"], "quantity": 120},
                {"product": items["FF-BR-GROWER"], "quantity": 80},
            ],
            notes="Weekly dealer order",
        )
        sales.submit_order(actor=store, order=order)
        sales.approve_order(actor=manager, order=order)
        order.refresh_from_db()
        delivery = sales.create_delivery(
            actor=store,
            order=order,
            quantities={line.pk: line.quantity for line in order.lines.all()},
            delivery_date=today,
            vehicle_no="BOGURA-TA 11-0457",
            driver_name="Jamal Uddin",
            driver_phone="+880 1700-000008",
        )
        invoice = sales.create_invoice(
            actor=manager, delivery=delivery, invoice_date=today, due_date=today + timedelta(days=30)
        )
        bank = Account.objects.filter(code="1130").first()
        if bank:
            sales.receive_payment(
                actor=manager,
                invoice=invoice,
                bank_account=bank,
                receipt_date=today,
                amount=Decimal("300000.00"),
                reference="TT-55821",
            )
        # One order waiting for approval and one draft.
        waiting = sales.create_feed_order(
            actor=store,
            customer=customers["CUS-003"],
            order_date=today,
            lines=[{"product": items["FF-BR-GROWER"], "quantity": 40}],
        )
        sales.submit_order(actor=store, order=waiting)
        sales.create_feed_order(
            actor=store,
            customer=customers["CUS-004"],
            order_date=today,
            lines=[{"product": items["FF-LY-LAYER"], "quantity": 25}],
            notes="Draft — farm to confirm quantity",
        )
        created["sales orders"] += 3

        # DOC bookings: today's hatch distributed and ordered; next week's hatch still open.
        hatch_now, hatch_next = today, today + timedelta(days=7)
        for code, qty, hatch in [
            ("CUS-003", 3000, hatch_now),
            ("CUS-001", 5000, hatch_now),
            ("CUS-004", 2000, hatch_next),
            ("CUS-002", 4000, hatch_next),
            ("CUS-003", 2500, hatch_next),
        ]:
            sales.create_booking(
                actor=store,
                customer=customers[code],
                product=items["DOC-BROILER"],
                hatch_date=hatch,
                quantity=qty,
                advance=Decimal(qty * 10),
            )
            created["DOC bookings"] += 1
        sales.distribute_hatch(actor=manager, product=items["DOC-BROILER"], hatch_date=hatch_now, available=6500)
        first = customers["CUS-003"].bookings.filter(hatch_date=hatch_now).first()
        doc_order = sales.create_doc_order(actor=store, booking=first)
        sales.submit_order(actor=store, order=doc_order)
        sales.approve_order(actor=manager, order=doc_order)
        created["sales orders"] += 1
        return created

    # --- Week 3: transportation ----------------------------------------------------------------------------

    def _seed_transport(self, admin) -> dict:
        """Vehicle types, four vehicles (one hired, one with insurance running out), a driver, one booking,
        two expenses and one month's rent. Fictional registration numbers. Runs once."""
        from datetime import timedelta

        from apps.accounting import services as gl
        from apps.accounting.models import Account
        from apps.transport import services as transport
        from apps.transport.models import CrewRole, TransportEmployee, Vehicle, VehicleType

        created = {"vehicles": 0}
        if Vehicle.objects.exists():
            return created
        manager = User.objects.filter(employee_id="PG-0002").first()
        if manager is None:
            return created
        gl.ensure_chart()
        today = timezone.localdate()
        types = {}
        for code, name, capacity in [
            ("TRUCK-7T", "Truck (7.5 ton)", 7500),
            ("COVERED-VAN", "Covered van", 3000),
            ("PICKUP", "Pickup", 1000),
        ]:
            types[code], _ = VehicleType.objects.get_or_create(
                code=code, defaults={"name": name, "capacity_kg": capacity}
            )
        year = today + timedelta(days=300)
        vehicles = {}
        for reg, vtype, ownership, owner, capacity, insurance in [
            ("BOGURA-TA 11-0457", "TRUCK-7T", "OWNED", "", 7500, year),
            ("BOGURA-TA 11-0512", "TRUCK-7T", "OWNED", "", 7500, today + timedelta(days=12)),
            ("DHAKA METRO-NA 14-2290", "COVERED-VAN", "OWNED", "", 3000, year),
            ("BOGURA-TA 12-1188", "TRUCK-7T", "RENTED", "Karim Transport Agency", 7500, year),
        ]:
            vehicles[reg] = Vehicle.objects.create(
                registration_no=reg,
                vehicle_type=types[vtype],
                ownership=ownership,
                owner_name=owner,
                capacity_kg=capacity,
                fitness_expiry=year,
                tax_token_expiry=year,
                insurance_expiry=insurance,
                route_permit_expiry=year,
            )
            created["vehicles"] += 1
        driver = None
        record = Employee.objects.filter(employee_id="PG-0008").first()
        if record and not TransportEmployee.objects.filter(employee=record).exists():
            driver = TransportEmployee.objects.create(
                employee=record,
                crew_role=CrewRole.DRIVER,
                licence_no="BG-0045821-HV",
                licence_expiry=today + timedelta(days=500),
            )
        transport.create_schedule(
            actor=manager,
            vehicle=vehicles["DHAKA METRO-NA 14-2290"],
            driver=driver,
            start_date=today + timedelta(days=2),
            end_date=today + timedelta(days=3),
            purpose="Vaccine pick-up from supplier, Dhaka",
        )
        cash = Account.objects.get(code=gl.CASH)
        bank = Account.objects.filter(code="1130").first() or Account.objects.get(code=gl.BANK)
        transport.record_expense(
            actor=manager,
            vehicle=vehicles["BOGURA-TA 11-0457"],
            expense_date=today,
            category="FUEL",
            amount=Decimal("9800.00"),
            paid_from=cash,
            reference="FS-2231",
            note="Diesel 85 L",
        )
        transport.record_expense(
            actor=manager,
            vehicle=vehicles["BOGURA-TA 11-0457"],
            expense_date=today,
            category="TOLL",
            amount=Decimal("1250.00"),
            paid_from=cash,
            note="Jamuna bridge toll",
        )
        transport.pay_rent(
            actor=manager,
            vehicle=vehicles["BOGURA-TA 12-1188"],
            period_from=today.replace(day=1),
            period_to=today,
            amount=Decimal("42000.00"),
            paid_from=bank,
            payment_date=today,
            reference="CHQ-004620",
        )
        return created

    # --- Week 3: distribution ------------------------------------------------------------------------------

    def _seed_distribution(self, admin) -> dict:
        """One trip with the dispatched dealer delivery: vehicle assigned, on the road, delivered, billed."""
        from apps.accounting.models import Account
        from apps.distribution import services as dist
        from apps.distribution.models import Trip
        from apps.transport.models import TransportEmployee, Vehicle

        created = {"trips": 0}
        if Trip.objects.exists():
            return created
        users = {u.employee_id: u for u in User.objects.filter(employee_id__in=["PG-0002", "PG-0003"])}
        free = list(dist.deliveries_free_for_trip()[:1])
        vehicle = Vehicle.objects.filter(registration_no="BOGURA-TA 11-0457").first()
        driver = TransportEmployee.objects.filter(employee__employee_id="PG-0008").first()
        if len(users) < 2 or not free or not vehicle or not driver:
            return created
        manager, store = users["PG-0002"], users["PG-0003"]
        today = timezone.localdate()
        trip = dist.create_trip(
            actor=store, trip_date=today, route="Bogura → Sherpur Road dealer point", deliveries=free
        )
        dist.assign_vehicle(actor=manager, trip=trip, vehicle=vehicle, driver=driver)
        dist.dispatch_trip(actor=store, trip=trip)
        dist.complete_trip(
            actor=store, trip=trip, delivered_stop_ids=list(trip.stops.values_list("pk", flat=True)), distance_km=38
        )
        cash = Account.objects.get(code="1110")
        dist.create_trip_bill(
            actor=manager,
            trip=trip,
            bill_date=today,
            rate_per_km=Decimal("55.00"),
            other_charges=Decimal("400.00"),
            paid_from=cash,
        )
        created["trips"] += 1
        return created
