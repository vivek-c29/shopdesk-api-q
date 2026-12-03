import pytest

from shopdesk.service import BadRequest


def place(service, clock, token, product):
    clock.advance(minutes=10)
    return service.place_order(token, [{"product_id": product.id, "quantity": 1}])


def ids(orders):
    return [o["id"] for o in orders]


def test_filter_by_status(service, clock, alice_token, staff_token, products):
    first = place(service, clock, alice_token, products["mug"])
    second = place(service, clock, alice_token, products["tee"])
    service.ship_order(staff_token, first["id"])

    assert ids(service.my_orders(alice_token, status="shipped")) == [first["id"]]
    assert ids(service.my_orders(alice_token, status="pending")) == [second["id"]]


def test_filter_by_several_statuses(service, clock, alice_token, staff_token, products):
    first = place(service, clock, alice_token, products["mug"])
    second = place(service, clock, alice_token, products["tee"])
    service.ship_order(staff_token, first["id"])

    both = service.my_orders(alice_token, status="Pending, shipped")

    assert ids(both) == [second["id"], first["id"]]


def test_status_filter_only_returns_own_orders(service, clock, alice_token, bob_token, products):
    mine = place(service, clock, alice_token, products["mug"])
    place(service, clock, bob_token, products["mug"])

    assert ids(service.my_orders(alice_token, status="pending")) == [mine["id"]]


def test_pages_start_at_one_and_run_newest_first(service, clock, alice_token, products):
    placed = [place(service, clock, alice_token, products["mug"])["id"] for _ in range(5)]
    newest_first = placed[::-1]

    assert ids(service.my_orders(alice_token, page=1, page_size=2)) == newest_first[0:2]
    assert ids(service.my_orders(alice_token, page=2, page_size=2)) == newest_first[2:4]
    assert ids(service.my_orders(alice_token, page=3, page_size=2)) == newest_first[4:]
    assert service.my_orders(alice_token, page=4, page_size=2) == []


def test_default_call_returns_recent_orders(service, clock, alice_token, products):
    placed = [place(service, clock, alice_token, products["mug"])["id"] for _ in range(3)]

    assert ids(service.my_orders(alice_token)) == placed[::-1]


@pytest.mark.parametrize("page, page_size", [(0, 10), (1, 0), (1, 51)])
def test_invalid_paging_is_rejected(service, alice_token, page, page_size):
    with pytest.raises(BadRequest):
        service.my_orders(alice_token, page=page, page_size=page_size)
