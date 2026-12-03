"""Sales reports for staff."""

import csv
import io
import sqlite3
from datetime import date

GROUPINGS = {
    "day": "substr(o.created_at, 1, 10)",
    "product": "i.product_name",
}


def sales_summary(
    conn: sqlite3.Connection, start: date, end: date, group_by: str = "day"
) -> list[dict]:
    """Units sold and gross sales per day or per product.

    Covers orders placed from start to end, both dates inclusive (UTC calendar
    days). Amounts are before order discounts.
    """
    if end < start:
        raise ValueError("end date is before start date")
    try:
        bucket = GROUPINGS[group_by]
    except KeyError:
        raise ValueError(f"group_by must be one of: {', '.join(GROUPINGS)}") from None

    sql = (
        f"SELECT {bucket} AS bucket, "
        "SUM(i.quantity) AS units, "
        "SUM(i.unit_price_cents * i.quantity) AS gross_cents "
        "FROM orders o JOIN order_items i ON i.order_id = o.id "
        "WHERE o.created_at >= ? "
        "AND o.created_at <= ? "
        "GROUP BY bucket ORDER BY bucket"
    )
    params = (start.isoformat(), end.isoformat())
    return [dict(row) for row in conn.execute(sql, params)]


def _cell(value: object) -> str:
    # Keep spreadsheet apps from treating text like "=SUM(A1)" as a formula.
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def to_csv(rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["bucket", "units", "gross_cents"])
    for row in rows:
        writer.writerow([_cell(row["bucket"]), row["units"], row["gross_cents"]])
    return out.getvalue()
