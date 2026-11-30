"""Procurement pages: create PO with lines, actions by role, receiving, lists, dashboard."""

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.purchasing.models import GoodsReceipt, POStatus, PurchaseOrder


def po_post_data(supplier, products_and_qty, **header):
    data = {
        "supplier": supplier.pk,
        "order_date": timezone.localdate().isoformat(),
        "expected_date": "",
        "notes": "",
        "lines-TOTAL_FORMS": str(len(products_and_qty)),
        "lines-INITIAL_FORMS": "0",
        "lines-MIN_NUM_FORMS": "1",
        "lines-MAX_NUM_FORMS": "1000",
    }
    for i, (product, qty) in enumerate(products_and_qty):
        data[f"lines-{i}-product"] = product.pk if product else ""
        data[f"lines-{i}-quantity"] = qty
        data[f"lines-{i}-unit_cost"] = ""
    data.update(header)
    return data


@pytest.mark.django_db
class TestCreateScreen:
    @pytest.mark.smoke
    def test_staff_creates_draft_with_lines(self, client_for, staff_emp, make_supplier, make_product):
        supplier, p1, p2 = make_supplier(), make_product(), make_product()
        response = client_for(staff_emp).post(
            reverse("purchasing:po_create"), po_post_data(supplier, [(p1, "10"), (p2, "3")])
        )
        po = PurchaseOrder.objects.get()
        assert response.status_code == 302 and response.url == reverse("purchasing:po_detail", args=[po.pk])
        assert po.status == POStatus.DRAFT and po.lines.count() == 2 and po.created_by == staff_emp

    def test_duplicate_product_lines_rejected(self, client_for, staff_emp, make_supplier, make_product):
        p = make_product()
        response = client_for(staff_emp).post(
            reverse("purchasing:po_create"), po_post_data(make_supplier(), [(p, "1"), (p, "2")])
        )
        assert response.status_code == 200 and "already on the order" in response.content.decode()
        assert not PurchaseOrder.objects.exists()

    def test_no_lines_rejected(self, client_for, staff_emp, make_supplier):
        data = po_post_data(make_supplier(), [])
        response = client_for(staff_emp).post(reverse("purchasing:po_create"), data)
        assert response.status_code == 200 and not PurchaseOrder.objects.exists()

    def test_inactive_supplier_not_offered(self, client_for, staff_emp, make_supplier):
        make_supplier(name="Closed Traders", is_active=False)
        html = client_for(staff_emp).get(reverse("purchasing:po_create")).content.decode()
        assert "Closed Traders" not in html

    def test_edit_draft_replaces_lines(self, client_for, staff_emp, make_po, make_product):
        po = make_po(staff_emp)
        new_product = make_product(sku="NEW-LINE-1")
        response = client_for(staff_emp).post(
            reverse("purchasing:po_update", args=[po.pk]), po_post_data(po.supplier, [(new_product, "7")])
        )
        assert response.status_code == 302
        assert list(po.lines.values_list("product__sku", "quantity_ordered")) == [("NEW-LINE-1", 7)]

    def test_submitted_po_cannot_be_edited(self, client_for, staff_emp, make_po):
        po = make_po(staff_emp, steps=["submit"])
        response = client_for(staff_emp).get(reverse("purchasing:po_update", args=[po.pk]), follow=True)
        assert "can no longer be edited" in response.content.decode()


@pytest.mark.django_db
class TestDetailAndActions:
    def test_buttons_follow_role_and_state(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit"])
        url = reverse("purchasing:po_detail", args=[po.pk])
        staff_html = client_for(staff_emp).get(url).content.decode()
        assert reverse("purchasing:po_approve", args=[po.pk]) not in staff_html
        manager_html = client_for(manager_emp).get(url).content.decode()
        assert reverse("purchasing:po_approve", args=[po.pk]) in manager_html

    def test_manager_sees_note_on_own_submitted_po(self, client_for, manager_emp, make_po):
        po = make_po(manager_emp, steps=["submit"])
        html = client_for(manager_emp).get(reverse("purchasing:po_detail", args=[po.pk])).content.decode()
        assert "another Manager or an Administrator must approve" in html
        assert reverse("purchasing:po_approve", args=[po.pk]) not in html

    def test_manager_posting_approve_on_own_po_gets_403(self, client_for, manager_emp, make_po):
        po = make_po(manager_emp, steps=["submit"])
        response = client_for(manager_emp).post(reverse("purchasing:po_approve", args=[po.pk]))
        assert response.status_code == 403
        po.refresh_from_db()
        assert po.status == POStatus.SUBMITTED

    def test_reject_with_reason_from_modal(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit"])
        client = client_for(manager_emp)
        client.post(reverse("purchasing:po_reject", args=[po.pk]), {"reason": ""})
        po.refresh_from_db()
        assert po.status == POStatus.SUBMITTED  # empty reason refused
        client.post(reverse("purchasing:po_reject", args=[po.pk]), {"reason": "Wrong prices"})
        po.refresh_from_db()
        assert po.status == POStatus.REJECTED

    def test_delete_draft(self, client_for, staff_emp, make_po):
        po = make_po(staff_emp)
        response = client_for(staff_emp).post(reverse("purchasing:po_delete", args=[po.pk]))
        assert response.url == reverse("purchasing:po_list")
        assert not PurchaseOrder.objects.exists()

    def test_staff_does_not_see_prices(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp)
        url = reverse("purchasing:po_detail", args=[po.pk])
        assert "Order total" not in client_for(staff_emp).get(url).content.decode()
        assert "Order total" in client_for(manager_emp).get(url).content.decode()


@pytest.mark.django_db
class TestReceiveScreen:
    def test_receive_through_form(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, quantities=(10,), steps=["submit", "approve"], approver=manager_emp)
        line = po.lines.get()
        response = client_for(staff_emp).post(
            reverse("purchasing:grn_create", args=[po.pk]),
            {
                "received_date": timezone.localdate().isoformat(),
                f"qty_{line.pk}": "6",
                "delivery_challan_no": "DC-1",
                "vehicle_no": "",
                "driver_name": "",
                "driver_phone": "",
                "remarks": "",
            },
        )
        receipt = GoodsReceipt.objects.get()
        assert response.url == reverse("purchasing:grn_detail", args=[receipt.pk])
        po.refresh_from_db()
        assert po.status == POStatus.PARTIALLY_RECEIVED

    def test_over_receipt_field_error(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, quantities=(5,), steps=["submit", "approve"], approver=manager_emp)
        line = po.lines.get()
        response = client_for(staff_emp).post(
            reverse("purchasing:grn_create", args=[po.pk]),
            {"received_date": timezone.localdate().isoformat(), f"qty_{line.pk}": "6"},
        )
        assert response.status_code == 200 and not GoodsReceipt.objects.exists()

    def test_future_received_date_rejected(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, quantities=(5,), steps=["submit", "approve"], approver=manager_emp)
        tomorrow = (timezone.localdate() + timezone.timedelta(days=1)).isoformat()
        response = client_for(staff_emp).post(
            reverse("purchasing:grn_create", args=[po.pk]), {"received_date": tomorrow, f"qty_{po.lines.get().pk}": "1"}
        )
        assert "cannot be in the future" in response.content.decode()

    def test_cannot_open_receive_page_for_draft(self, client_for, staff_emp, make_po):
        po = make_po(staff_emp)
        response = client_for(staff_emp).get(reverse("purchasing:grn_create", args=[po.pk]), follow=True)
        assert "cannot be received" in response.content.decode()


@pytest.mark.django_db
class TestListsAndDashboard:
    def test_approvals_list_shows_only_submitted(self, client_for, staff_emp, manager_emp, make_po):
        submitted = make_po(staff_emp, steps=["submit"])
        draft = make_po(staff_emp)
        html = client_for(manager_emp).get(reverse("purchasing:po_approvals")).content.decode()
        assert submitted.po_number in html and draft.po_number not in html

    def test_po_list_filters(self, client_for, staff_emp, make_po, make_supplier):
        a = make_po(staff_emp, supplier=make_supplier(name="Alpha Agro"))
        b = make_po(staff_emp, supplier=make_supplier(name="Beta Bags"), steps=["submit"])
        client = client_for(staff_emp)
        html = client.get(reverse("purchasing:po_list"), {"q": "alpha"}).content.decode()
        assert a.po_number in html and b.po_number not in html
        html = client.get(reverse("purchasing:po_list"), {"status": "SUBMITTED"}).content.decode()
        assert b.po_number in html and a.po_number not in html

    def test_grn_list_shows_awaiting_orders(self, client_for, staff_emp, manager_emp, make_po):
        po = make_po(staff_emp, steps=["submit", "approve"], approver=manager_emp)
        html = client_for(staff_emp).get(reverse("purchasing:grn_list")).content.decode()
        assert po.po_number in html and reverse("purchasing:grn_create", args=[po.pk]) in html

    def test_procurement_overview_counts(self, client_for, staff_emp, manager_emp, make_po):
        make_po(staff_emp, steps=["submit"])
        html = client_for(manager_emp).get(reverse("core:module", args=["procurement"])).content.decode()
        assert "waiting for approval" in html

    def test_po_list_query_count(self, client_for, staff_emp, make_po, django_assert_max_num_queries):
        for _ in range(8):
            make_po(staff_emp)
        client = client_for(staff_emp)
        with django_assert_max_num_queries(12):
            client.get(reverse("purchasing:po_list"))
