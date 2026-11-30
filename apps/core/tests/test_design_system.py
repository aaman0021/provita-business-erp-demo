"""Shared UI components (Phase 1): semantic status badges, table footer/pagination, confirmation dialog,
registry for module overviews and badges."""

import pytest
from django.template import Context, Template
from django.test import RequestFactory
from django.urls import reverse

from apps.catalog.models import Product
from apps.core import registry
from apps.core.pagination import PAGE_SIZE, paginate
from apps.core.templatetags.erp_tags import STATUS_TONES, status_badge, status_tone


class TestStatusBadges:
    @pytest.mark.parametrize(
        "status, tone",
        [
            ("APPROVED", "success"),
            ("RECEIVED", "success"),
            ("ACTIVE", "success"),
            ("OK", "success"),
            ("SUBMITTED", "warning"),
            ("PARTIALLY_ISSUED", "warning"),
            ("LOW", "warning"),
            ("REJECTED", "danger"),
            ("OUT", "danger"),
            ("DRAFT", "neutral"),
            ("CANCELLED", "neutral"),
            ("CLOSED", "neutral"),
            ("INACTIVE", "neutral"),
            ("ISSUE", "info"),
            ("ADJUSTMENT_IN", "info"),
        ],
    )
    def test_same_status_same_colour_everywhere(self, status, tone):
        assert status_tone(status) == tone
        assert f"tone-{tone}" in status_badge(status, "x")

    def test_unknown_status_is_neutral_and_case_insensitive(self):
        assert status_tone("something-new") == "neutral"
        assert status_tone("approved") == "success"

    def test_each_status_has_exactly_one_tone(self):
        seen = [s for statuses in STATUS_TONES.values() for s in statuses]
        assert len(seen) == len(set(seen))

    def test_label_is_escaped(self):
        html = status_badge("DRAFT", "<b>x</b>")
        assert "<b>" not in html and "&lt;b&gt;" in html

    def test_default_label_from_status(self):
        assert ">Partially received<" in status_badge("PARTIALLY_RECEIVED")

    def test_every_po_and_requisition_status_has_a_deliberate_tone(self):
        from apps.purchasing.models import POStatus
        from apps.requisitions.models import SRStatus

        known = {s for statuses in STATUS_TONES.values() for s in statuses}
        assert set(POStatus.values) <= known
        assert set(SRStatus.values) <= known


@pytest.mark.django_db
class TestPagination:
    @pytest.mark.parametrize(
        "value, expected",
        [
            ("10", 10),
            ("50", 50),
            ("100", 100),
            ("7", PAGE_SIZE),
            ("abc", PAGE_SIZE),
            ("", PAGE_SIZE),
            ("-10", PAGE_SIZE),
        ],
    )
    def test_rows_per_page_allow_list(self, value, expected):
        request = RequestFactory().get("/", {"per_page": value})
        assert paginate(request, Product.objects.all()).paginator.per_page == expected

    def test_footer_shows_range_and_keeps_filters(self, client_for, staff_emp, make_product):
        for i in range(12):
            make_product(sku=f"PAGE-{i:02d}")
        html = (
            client_for(staff_emp)
            .get(reverse("catalog:product_list"), {"q": "PAGE", "per_page": "10", "page": "2"})
            .content.decode()
        )
        assert "Showing 11–12 of 12" in html and "products" in html
        assert '<input type="hidden" name="q" value="PAGE">' in html  # rows-per-page form keeps the search
        assert '<option value="10" selected>' in html

    def test_empty_list_footer(self, client_for, staff_emp):
        html = client_for(staff_emp).get(reverse("suppliers:supplier_list")).content.decode()
        assert "No suppliers" in html


@pytest.mark.django_db
class TestConfirmationAndLayout:
    def test_confirm_dialog_present_on_app_pages(self, client_for, staff_emp):
        html = client_for(staff_emp).get(reverse("core:dashboard")).content.decode()
        assert 'id="confirmModal"' in html and 'id="confirmModalOk"' in html

    def test_lists_use_the_table_system(self, client_for, admin_emp):
        client = client_for(admin_emp)
        for name in (
            "catalog:product_list",
            "suppliers:supplier_list",
            "inventory:stock_levels",
            "inventory:stock_ledger",
            "purchasing:po_list",
            "requisitions:sr_list",
            "accounts:employee_list",
        ):
            html = client.get(reverse(name)).content.decode()
            assert "data-table" in html and "table-card" in html and "table-footer" in html, name

    def test_row_actions_menu(self, client_for, manager_emp, make_category):
        make_category(name="Packaging")
        html = client_for(manager_emp).get(reverse("catalog:category_list")).content.decode()
        assert 'aria-label="Actions for Packaging"' in html and "dropdown-item" in html

    def test_sidebar_sections(self, client_for, admin_emp):
        html = client_for(admin_emp).get(reverse("core:dashboard")).content.decode()
        assert html.index(">People<") < html.index(">Operations<")


@pytest.mark.django_db
class TestRegistry:
    def test_sections_are_ordered_and_permission_aware(self, rf, staff_emp, manager_emp):
        request = rf.get("/")
        request.user = staff_emp
        titles = [s["title"] for s in registry.overview_sections("inventory", request)]
        assert titles == ["Stock", "Store requisitions"]
        request.user = staff_emp
        assert registry.overview_sections("administration", request) == []  # staff cannot see employees

    def test_badge_providers_cover_work_queues(self, manager_emp):
        counts = registry.badge_counts(manager_emp)
        assert {
            "purchasing:po_approvals",
            "purchasing:grn_list",
            "requisitions:sr_approvals",
            "requisitions:sr_to_issue",
            "inventory:stock_levels",
        } <= set(counts)

    def test_registration_is_idempotent(self):
        before = len(registry._sections)

        @registry.overview_section("masters", order=999)
        def extra(request):
            return None

        registry.overview_section("masters", order=999)(extra)
        assert len(registry._sections) == before + 1
        registry._sections[:] = [s for s in registry._sections if s.func is not extra]


def test_hidden_query_inputs_skip_excluded_keys(rf):
    request = rf.get("/", {"q": "x", "page": "3", "per_page": "10", "status": ["A", "B"]})
    html = Template('{% load erp_tags %}{% hidden_query_inputs "page" "per_page" %}').render(
        Context({"request": request})
    )
    assert 'name="q" value="x"' in html and html.count('name="status"') == 2
    assert 'name="page"' not in html and 'name="per_page"' not in html
