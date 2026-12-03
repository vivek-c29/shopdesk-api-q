import pytest

from shopdesk import inventory
from shopdesk.service import BadRequest, Forbidden, NotFound


def skus(result):
    return [p["sku"] for p in result["products"]]


def test_lists_products_at_or_below_the_threshold(service, staff_token, products):
    result = service.low_stock(staff_token, threshold=5)

    assert result["threshold"] == 5
    assert result["target_level"] == 20
    assert result["products"] == [
        {"id": products["cap"].id, "sku": "CAP-03", "name": "Canvas cap", "stock": 3,
         "reorder_quantity": 17},
        {"id": products["tee"].id, "sku": "TEE-02", "name": "Logo t-shirt", "stock": 5,
         "reorder_quantity": 15},
    ]


def test_default_threshold(service, staff_token, products):
    assert service.low_stock(staff_token)["threshold"] == 5
    assert skus(service.low_stock(staff_token)) == ["CAP-03", "TEE-02"]


def test_reorder_quantity_uses_the_target_level(service, staff_token, products):
    result = service.low_stock(staff_token, threshold=5, target_level=8)

    assert [p["reorder_quantity"] for p in result["products"]] == [5, 3]


def test_sold_out_products_come_first(service, conn, staff_token, products):
    inventory.reserve(conn, products["tee"].id, 5)
    conn.commit()

    assert skus(service.low_stock(staff_token, threshold=3)) == ["TEE-02", "CAP-03"]


def test_threshold_zero_lists_only_sold_out_products(service, conn, staff_token, products):
    inventory.reserve(conn, products["cap"].id, 3)
    conn.commit()

    assert skus(service.low_stock(staff_token, threshold=0)) == ["CAP-03"]


def test_deactivated_products_are_left_out(service, staff_token, products):
    service.set_active(staff_token, products["cap"].id, False)

    assert skus(service.low_stock(staff_token, threshold=5)) == ["TEE-02"]


@pytest.mark.parametrize("threshold, target_level", [(-1, 20), (5, 5), (10, 4)])
def test_bad_low_stock_arguments_are_rejected(service, staff_token, threshold, target_level):
    with pytest.raises(BadRequest):
        service.low_stock(staff_token, threshold=threshold, target_level=target_level)


def test_receive_delivery(service, staff_token, products):
    result = service.receive_delivery(staff_token, [
        {"product_id": products["cap"].id, "quantity": 17},
        {"product_id": products["tee"].id, "quantity": 15},
    ])

    assert result == {"products": [
        {"product_id": products["cap"].id, "stock": 20},
        {"product_id": products["tee"].id, "stock": 20},
    ]}
    assert service.low_stock(staff_token)["products"] == []


def test_repeated_lines_in_a_delivery_add_up(service, staff_token, products):
    cap = products["cap"].id
    result = service.receive_delivery(staff_token, [
        {"product_id": cap, "quantity": 2},
        {"product_id": cap, "quantity": 5},
    ])

    assert result == {"products": [{"product_id": cap, "stock": 10}]}


def test_delivery_with_an_unknown_product_changes_nothing(service, conn, staff_token, products):
    with pytest.raises(NotFound):
        service.receive_delivery(staff_token, [
            {"product_id": products["cap"].id, "quantity": 10},
            {"product_id": 999, "quantity": 1},
        ])

    assert inventory.stock_level(conn, products["cap"].id) == 3


@pytest.mark.parametrize("items", [
    [],
    [{"product_id": 1}],
    [{"product_id": 1, "quantity": 0}],
])
def test_bad_delivery_lines_are_rejected(service, staff_token, products, items):
    with pytest.raises(BadRequest):
        service.receive_delivery(staff_token, items)


def test_stock_tools_are_staff_only(service, alice_token):
    with pytest.raises(Forbidden):
        service.low_stock(alice_token)
    with pytest.raises(Forbidden):
        service.receive_delivery(alice_token, [{"product_id": 1, "quantity": 1}])
