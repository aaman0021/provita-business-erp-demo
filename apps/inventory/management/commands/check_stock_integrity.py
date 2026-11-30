"""Compare every product's stored stock with its movement ledger (FR-INV-06).

    python manage.py check_stock_integrity

Exits with code 1 if any product is out of balance, so it can be used in scripts.
"""

import sys

from django.core.management.base import BaseCommand

from apps.inventory.services import check_stock_integrity


class Command(BaseCommand):
    help = "Check that quantity on hand equals the sum of stock movements for every product."

    def handle(self, *args, **options):
        problems = check_stock_integrity()
        if not problems:
            self.stdout.write(self.style.SUCCESS("Stock ledger is consistent for every product."))
            return
        self.stdout.write(self.style.ERROR(f"{len(problems)} product(s) out of balance:"))
        for problem in problems:
            self.stdout.write(f"  - {problem}")
        sys.exit(1)
