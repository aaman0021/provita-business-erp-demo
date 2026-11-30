"""A small report framework (plan §5.6): every report is a filter form, a list of columns, a row
builder and optional totals. One page template shows any report, and one CSV export serves them all.

Adding a report = one subclass of `Report` in definitions.py, decorated with `@register`. Its URL,
screen, CSV export, permission check and audit-log entry come from the framework.
"""

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import StringIO

from django import forms
from django.utils import timezone

from apps.core.forms import BootstrapFormMixin

# Hard limit for one CSV file, so an export can never exhaust the server's memory.
MAX_EXPORT_ROWS = 50_000

# Cells starting with these characters are treated as formulas by Excel/LibreOffice (CSV injection).
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    # text | num | money | date | datetime | status | sku | link
    kind: str = "text"
    # Hide the column on narrow screens (still exported).
    wide_only: bool = False


@dataclass
class Total:
    label: str
    value: object
    kind: str = "num"
    accent: str = "violet"
    icon: str = "bi-calculator"


@dataclass
class Status:
    """A status cell: the code drives the badge colour, the label is shown and exported."""

    code: str
    label: str

    def __str__(self):
        return self.label


@dataclass
class Link:
    """A cell that links to a record on screen; exported as its text."""

    text: str
    url: str

    def __str__(self):
        return self.text


class ReportFilterForm(BootstrapFormMixin, forms.Form):
    """Base for report filter forms: a date range that must be in order, if the form has one."""

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned


class Report:
    """Base class. Subclasses set the class attributes below and implement queryset() and row()."""

    key = ""
    title = ""
    description = ""
    icon = "bi-bar-chart-line"
    accent = "violet"
    permission = ""  # an action code from apps/accounts/permissions.py
    category = ""  # report group shown together, e.g. "inventory" (see views.category_view)
    noun, noun_plural = "row", "rows"
    form_class: type[forms.Form] = ReportFilterForm
    columns: tuple[Column, ...] = ()

    # --- To implement in each report -------------------------------------------------------
    def default_filters(self) -> dict:
        """Filters used when the page is opened without any (e.g. 'last 30 days')."""
        return {}

    def queryset(self, filters: dict, user):
        """All matching records (a QuerySet or a list), in display order."""
        raise NotImplementedError

    def row(self, obj) -> dict:
        """One record as {column key: value}."""
        raise NotImplementedError

    def totals(self, records, filters: dict, user) -> list[Total]:
        return []

    # --- Shared behaviour -------------------------------------------------------------------
    def bind_form(self, data):
        """Return (form, filters). Without query parameters the defaults apply; invalid filters give
        `None` (the page then shows the errors and no data)."""
        defaults = self.default_filters()
        if not data:
            form = self.form_class(initial=defaults)
            return form, {name: defaults.get(name, f.initial) for name, f in form.fields.items()}
        data = data.copy()
        for name, value in defaults.items():  # a filter that was not sent keeps its default
            if name not in data:
                data[name] = value.isoformat() if hasattr(value, "isoformat") else value
        form = self.form_class(data)
        return form, (form.cleaned_data if form.is_valid() else None)

    def filter_summary(self, filters: dict) -> dict:
        """Filters as plain text, for the audit log entry of an export."""
        return {k: str(v) for k, v in (filters or {}).items() if v not in (None, "", [])}


REPORTS: dict[str, Report] = {}


def register(cls):
    report = cls()
    REPORTS[report.key] = report
    return cls


# --- CSV export ----------------------------------------------------------------------------


def safe_cell(value) -> str | int | Decimal:
    """Plain values for CSV. Text that a spreadsheet would run as a formula is prefixed with ' (SEC-12).
    Numbers stay numbers (a negative quantity is data, not a formula)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, Decimal, float)):
        return value
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)
    if text.startswith(FORMULA_PREFIXES):
        return "'" + text
    return text


def build_csv(report: Report, records) -> tuple[str, int]:
    """Return (CSV text, number of data rows). A UTF-8 BOM is added by the view so Excel opens ৳ correctly."""
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow([c.label for c in report.columns])
    count = 0
    iterable = records.iterator() if hasattr(records, "iterator") else records
    for obj in iterable:
        if count >= MAX_EXPORT_ROWS:
            break
        values = report.row(obj)
        writer.writerow([safe_cell(values.get(c.key)) for c in report.columns])
        count += 1
    return buffer.getvalue(), count
