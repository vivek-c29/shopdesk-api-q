from datetime import date

import pytest

from shopdesk.service import BadRequest


def basket(product, quantity=1):
    return [{"product_id": product.id, "quantity": quantity}]


@pytest.fixture
def codes(service, staff_token):
    service.create_discount_code(staff_token, "WINTER20", 20, date(2026, 12, 31), max_uses=100)
    service.create_discount_code(
        staff_token, "BIGSPEND", 10, date(2026, 12, 31), max_uses=100, min_subtotal_cents=5000
    )
    service.create_discount_code(staff_token, "SUMMER", 15, date(2026, 8, 31), max_uses=100)


def test_preview_valid_code(service, alice_token, products, codes):
    preview = service.preview_discount(alice_token, "winter20", basket(products["tee"], 2))

    assert preview == {
        "valid": True,
        "message": "",
        "subtotal_cents": 5000,
        "discount_cents": 1000,
        "total_cents": 4000,
    }


def test_preview_explains_minimum_spend(service, alice_token, products, codes):
    preview = service.preview_discount(alice_token, "BIGSPEND", basket(products["mug"]))

    assert preview["valid"] is False
    assert preview["message"] == "That code needs an order of at least $50.00."
    assert preview["total_cents"] == 1200


def test_preview_explains_expired_code(service, alice_token, products, codes):
    preview = service.preview_discount(alice_token, "SUMMER", basket(products["mug"]))

    assert preview["valid"] is False
    assert preview["message"] == "That code expired on 2026-08-31."


def test_preview_unknown_code(service, alice_token, products, codes):
    preview = service.preview_discount(alice_token, "FREESTUFF", basket(products["mug"]))

    assert preview["valid"] is False
    assert preview["discount_cents"] == 0


def test_preview_does_not_use_up_the_code(service, conn, alice_token, products, codes):
    service.preview_discount(alice_token, "WINTER20", basket(products["mug"]))

    row = conn.execute("SELECT times_used FROM discount_codes WHERE code = 'WINTER20'").fetchone()
    assert row["times_used"] == 0


def test_preview_with_unavailable_product(service, alice_token, codes):
    with pytest.raises(BadRequest):
        service.preview_discount(alice_token, "WINTER20", [{"product_id": 999, "quantity": 1}])
