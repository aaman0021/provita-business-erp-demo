"""Shared pytest fixtures. Every test builds its own data; tests never depend on each other."""

import itertools

import pytest

from apps.accounts.models import Role, User

TEST_PASSWORD = "Str0ng-Test-Pass!"  # test-only value, used with the fast MD5 hasher
_counter = itertools.count(1)


@pytest.fixture
def make_employee(db):
    def _make(role=Role.STAFF, employee_id=None, password=TEST_PASSWORD, **extra):
        n = next(_counter)
        extra.setdefault("full_name", f"Test Employee {n}")
        return User.objects.create_user(
            employee_id=employee_id or f"TST-{n:04d}", password=password, role=role, **extra
        )

    return _make


@pytest.fixture
def admin_emp(make_employee):
    return make_employee(role=Role.ADMIN, full_name="Alice Admin")


@pytest.fixture
def manager_emp(make_employee):
    return make_employee(role=Role.MANAGER, full_name="Mona Manager")


@pytest.fixture
def staff_emp(make_employee):
    return make_employee(role=Role.STAFF, full_name="Sami Staff")


@pytest.fixture
def client_for(client):
    """Return a test client logged in as the given user."""

    def _login(user):
        client.force_login(user)
        return client

    return _login


# --- Masters data builders ------------------------------------------------------------


@pytest.fixture
def owner(make_employee):
    """A neutral 'created_by' user for master data built in tests."""
    return make_employee(role=Role.ADMIN, full_name="Data Owner")


@pytest.fixture
def make_category(db):
    from apps.catalog.models import Category

    def _make(name=None, **extra):
        return Category.objects.create(name=name or f"Category {next(_counter)}", **extra)

    return _make


@pytest.fixture
def make_supplier(db, owner):
    from apps.suppliers.models import Supplier

    def _make(code=None, name=None, **extra):
        n = next(_counter)
        extra.setdefault("created_by", owner)
        return Supplier.objects.create(code=code or f"TS-{n:04d}", name=name or f"Supplier {n}", **extra)

    return _make


@pytest.fixture
def make_product(db, owner, make_category):
    from decimal import Decimal

    from apps.catalog.models import Product

    def _make(sku=None, category=None, **extra):
        n = next(_counter)
        extra.setdefault("name", f"Product {n}")
        extra.setdefault("cost_price", Decimal("10.00"))
        extra.setdefault("selling_price", Decimal("12.00"))
        extra.setdefault("created_by", owner)
        return Product.objects.create(sku=sku or f"TP-{n:05d}", category=category or make_category(), **extra)

    return _make
