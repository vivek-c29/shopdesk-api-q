import pytest

from shopdesk import inventory
from shopdesk.service import BadRequest, Forbidden, NotFound


def test_staff_adjust_stock_up_and_down(service, staff_token, products):
    mug = products["mug"].id

    assert service.adjust_stock(staff_token, mug, -3, "damaged in transit")["stock"] == 7
    assert service.adjust_stock(staff_token, mug, 2, "found in back room")["stock"] == 9


def test_adjustments_are_logged(service, conn, staff_token, products):
    service.adjust_stock(staff_token, products["cap"].id, -1, " water damage ")

    rows = conn.execute("SELECT product_id, delta, reason FROM stock_adjustments").fetchall()
    assert [tuple(row) for row in rows] == [(products["cap"].id, -1, "water damage")]


def test_adjustment_cannot_take_stock_below_zero(service, conn, staff_token, products):
    with pytest.raises(BadRequest):
        service.adjust_stock(staff_token, products["cap"].id, -4, "miscount")

    assert inventory.stock_level(conn, products["cap"].id) == 3


@pytest.mark.parametrize("delta, reason", [(0, "no change"), (1, "   ")])
def test_adjustment_needs_a_delta_and_a_reason(service, staff_token, products, delta, reason):
    with pytest.raises(BadRequest):
        service.adjust_stock(staff_token, products["mug"].id, delta, reason)


def test_adjust_unknown_product(service, staff_token):
    with pytest.raises(NotFound):
        service.adjust_stock(staff_token, 999, 1, "delivery")


def test_customers_cannot_change_stock(service, alice_token, products):
    with pytest.raises(Forbidden):
        service.adjust_stock(alice_token, products["mug"].id, 5, "mine now")
    with pytest.raises(Forbidden):
        service.import_stock(alice_token, "sku,quantity\nMUG-01,100\n")


def test_import_sets_counted_stock(service, conn, staff_token, products):
    result = service.import_stock(staff_token, "sku,quantity\nmug-01,25\nCAP-03, 0\n")

    assert result == {"updated": 2}
    assert inventory.stock_level(conn, products["mug"].id) == 25
    assert inventory.stock_level(conn, products["cap"].id) == 0
    assert inventory.stock_level(conn, products["tee"].id) == 5


@pytest.mark.parametrize("csv_text", [
    "sku,quantity\nMUG-01,lots\n",
    "sku,quantity\nNOPE-99,4\n",
    "sku,quantity\nMUG-01,-2\n",
    "product,count\nMUG-01,4\n",
    "",
])
def test_invalid_import_is_rejected(service, staff_token, products, csv_text):
    with pytest.raises(BadRequest):
        service.import_stock(staff_token, csv_text)


def test_import_error_names_the_line(service, staff_token, products):
    with pytest.raises(BadRequest, match="line 3"):
        service.import_stock(staff_token, "sku,quantity\nMUG-01,4\nTEE-02,many\n")
