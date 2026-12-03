import pytest

from shopdesk import inventory
from shopdesk.service import Conflict, NotFound


def place(service, token, product, quantity=1):
    return service.place_order(token, [{"product_id": product.id, "quantity": quantity}])


def test_customer_cancels_a_recent_order(service, conn, clock, alice_token, products):
    order = place(service, alice_token, products["tee"], quantity=2)
    clock.advance(minutes=10)

    cancelled = service.cancel_order(alice_token, order["id"])

    assert cancelled["status"] == "cancelled"
    assert inventory.stock_level(conn, products["tee"].id) == 5


def test_cancel_is_allowed_up_to_thirty_minutes(service, clock, alice_token, products):
    order = place(service, alice_token, products["mug"])
    clock.advance(minutes=30)

    assert service.cancel_order(alice_token, order["id"])["status"] == "cancelled"


def test_cancel_window_closes_after_thirty_minutes(service, conn, clock, alice_token, products):
    order = place(service, alice_token, products["mug"])
    clock.advance(minutes=31)

    with pytest.raises(Conflict):
        service.cancel_order(alice_token, order["id"])
    assert inventory.stock_level(conn, products["mug"].id) == 9


def test_shipped_order_cannot_be_cancelled(service, alice_token, staff_token, products):
    order = place(service, alice_token, products["mug"])
    service.ship_order(staff_token, order["id"])

    with pytest.raises(Conflict):
        service.cancel_order(alice_token, order["id"])


def test_order_cannot_be_cancelled_twice(service, conn, alice_token, products):
    order = place(service, alice_token, products["cap"])
    service.cancel_order(alice_token, order["id"])

    with pytest.raises(Conflict):
        service.cancel_order(alice_token, order["id"])
    assert inventory.stock_level(conn, products["cap"].id) == 3


def test_cancelled_order_cannot_be_shipped(service, alice_token, staff_token, products):
    order = place(service, alice_token, products["mug"])
    service.cancel_order(alice_token, order["id"])

    with pytest.raises(Conflict):
        service.ship_order(staff_token, order["id"])


def test_cancel_unknown_order(service, alice_token):
    with pytest.raises(NotFound):
        service.cancel_order(alice_token, 999)
