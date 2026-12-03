import pytest

from shopdesk.service import Conflict, NotFound


def lines(*pairs):
    return [{"product_id": product.id, "quantity": quantity} for product, quantity in pairs]


def test_reorder_uses_same_items_at_current_prices(service, alice_token, staff_token, products):
    old = service.place_order(alice_token, lines((products["mug"], 2), (products["tee"], 1)))
    service.set_price(staff_token, products["mug"].id, 1400)

    result = service.reorder(alice_token, old["id"])

    new = result["order"]
    assert new["id"] != old["id"]
    assert [(i["name"], i["quantity"], i["unit_price_cents"]) for i in new["items"]] == [
        ("Enamel mug", 2, 1400),
        ("Logo t-shirt", 1, 2500),
    ]
    assert new["total_cents"] == 2 * 1400 + 2500
    assert result["skipped"] == []


def test_reorder_skips_products_no_longer_for_sale(service, alice_token, staff_token, products):
    old = service.place_order(alice_token, lines((products["mug"], 1), (products["cap"], 1)))
    service.set_active(staff_token, products["cap"].id, False)

    result = service.reorder(alice_token, old["id"])

    assert [i["name"] for i in result["order"]["items"]] == ["Enamel mug"]
    assert result["skipped"] == [{"product_id": products["cap"].id, "name": "Canvas cap"}]


def test_reorder_with_nothing_available(service, alice_token, staff_token, products):
    old = service.place_order(alice_token, lines((products["tee"], 1)))
    service.set_active(staff_token, products["tee"].id, False)

    with pytest.raises(Conflict):
        service.reorder(alice_token, old["id"])


def test_reorder_when_stock_has_run_out(service, alice_token, products):
    old = service.place_order(alice_token, lines((products["cap"], 3)))

    with pytest.raises(Conflict):
        service.reorder(alice_token, old["id"])


def test_cannot_reorder_someone_elses_order(service, alice_token, bob_token, products):
    old = service.place_order(alice_token, lines((products["mug"], 1)))

    with pytest.raises(NotFound):
        service.reorder(bob_token, old["id"])


def test_reorder_unknown_order(service, alice_token):
    with pytest.raises(NotFound):
        service.reorder(alice_token, 999)
