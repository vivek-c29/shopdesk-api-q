from datetime import date, datetime, timezone

import pytest

from shopdesk import reports
from shopdesk.service import BadRequest, Forbidden, NotFound, ShopService


def at(month, day, hour=12):
    return datetime(2026, month, day, hour, 0, tzinfo=timezone.utc)


@pytest.fixture
def shop(conn, clock, tmp_path):
    return ShopService(conn, now=clock, report_dir=tmp_path / "reports")


def buy(shop, clock, token, product, when, quantity=1):
    clock.current = when
    return shop.place_order(token, [{"product_id": product.id, "quantity": quantity}])


@pytest.fixture
def november_sales(shop, clock, alice_token, products):
    buy(shop, clock, alice_token, products["mug"], at(10, 28))
    buy(shop, clock, alice_token, products["mug"], at(11, 1, hour=9), quantity=2)
    buy(shop, clock, alice_token, products["tee"], at(11, 3))
    buy(shop, clock, alice_token, products["mug"], at(11, 10))
    buy(shop, clock, alice_token, products["tee"], at(11, 15, hour=8))
    buy(shop, clock, alice_token, products["cap"], at(12, 1))


def test_daily_summary(conn, november_sales):
    rows = reports.sales_summary(conn, date(2026, 11, 1), date(2026, 11, 30))

    assert rows == [
        {"bucket": "2026-11-01", "units": 2, "gross_cents": 2400},
        {"bucket": "2026-11-03", "units": 1, "gross_cents": 2500},
        {"bucket": "2026-11-10", "units": 1, "gross_cents": 1200},
        {"bucket": "2026-11-15", "units": 1, "gross_cents": 2500},
    ]


def test_summary_by_product(conn, november_sales):
    rows = reports.sales_summary(conn, date(2026, 11, 1), date(2026, 11, 30), group_by="product")

    assert rows == [
        {"bucket": "Enamel mug", "units": 3, "gross_cents": 3600},
        {"bucket": "Logo t-shirt", "units": 2, "gross_cents": 5000},
    ]


def test_orders_outside_the_range_are_left_out(conn, november_sales):
    rows = reports.sales_summary(conn, date(2026, 11, 2), date(2026, 11, 9))

    assert [r["bucket"] for r in rows] == ["2026-11-03"]


@pytest.mark.parametrize("start, end, group_by", [
    (date(2026, 11, 30), date(2026, 11, 1), "day"),
    (date(2026, 11, 1), date(2026, 11, 30), "week"),
])
def test_invalid_summary_arguments(conn, start, end, group_by):
    with pytest.raises(ValueError):
        reports.sales_summary(conn, start, end, group_by)


def test_csv_escapes_formula_like_text():
    text = reports.to_csv([{"bucket": "=HYPERLINK(1)", "units": 1, "gross_cents": 100}])

    assert text.splitlines() == ["bucket,units,gross_cents", "'=HYPERLINK(1),1,100"]


def test_generate_list_and_download(shop, staff_token, november_sales):
    created = shop.generate_sales_report(staff_token, "2026-11-01", "2026-11-30")

    assert created == {"name": "sales-day-2026-11-01-2026-11-30.csv", "rows": 4}
    assert shop.list_reports(staff_token) == [created["name"]]
    content = shop.download_report(staff_token, created["name"])
    assert content.splitlines()[0] == "bucket,units,gross_cents"
    assert "2026-11-03,1,2500" in content


def test_bad_report_request(shop, staff_token):
    with pytest.raises(BadRequest):
        shop.generate_sales_report(staff_token, "2026-11-01", "not-a-date")
    with pytest.raises(BadRequest):
        shop.generate_sales_report(staff_token, "2026-11-01", "2026-11-30", group_by="hour")


def test_download_unknown_report(shop, staff_token):
    with pytest.raises(NotFound):
        shop.download_report(staff_token, "sales-day-2020-01-01-2020-01-31.csv")


def test_reports_are_staff_only(shop, alice_token):
    with pytest.raises(Forbidden):
        shop.generate_sales_report(alice_token, "2026-11-01", "2026-11-30")
    with pytest.raises(Forbidden):
        shop.list_reports(alice_token)
    with pytest.raises(Forbidden):
        shop.download_report(alice_token, "anything.csv")
