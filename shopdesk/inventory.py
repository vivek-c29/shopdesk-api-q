"""Stock levels."""

import sqlite3
from collections.abc import Iterable
from datetime import datetime

from .db import utcnow


class OutOfStock(Exception):
    def __init__(self, product_id: int, requested: int):
        super().__init__(f"not enough stock for product {product_id} (requested {requested})")
        self.product_id = product_id
        self.requested = requested


def stock_level(conn: sqlite3.Connection, product_id: int) -> int:
    row = conn.execute("SELECT stock FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise LookupError(f"no product with id {product_id}")
    return row["stock"]


def reserve(conn: sqlite3.Connection, product_id: int, quantity: int) -> None:
    """Take quantity units out of stock, or raise OutOfStock if there aren't enough."""
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    cur = conn.execute(
        "UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?",
        (quantity, product_id, quantity),
    )
    if cur.rowcount == 0:
        raise OutOfStock(product_id, quantity)


def release(conn: sqlite3.Connection, product_id: int, quantity: int) -> None:
    """Put quantity units back into stock (deliveries, returns)."""
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    conn.execute(
        "UPDATE products SET stock = stock + ? WHERE id = ?", (quantity, product_id)
    )


def adjust_stock(
    conn: sqlite3.Connection,
    product_id: int,
    delta: int,
    reason: str,
    user_id: int,
    now: datetime | None = None,
) -> int:
    """Correct the stock level by delta (positive or negative) and log who did it and why.

    Stock never goes below zero. Returns the new stock level.
    """
    if delta == 0:
        raise ValueError("delta must not be zero")
    if not reason.strip():
        raise ValueError("a reason is required")
    row = conn.execute("SELECT stock FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise LookupError(f"no product with id {product_id}")
    new_stock = row["stock"] + delta
    if new_stock < 0:
        raise ValueError(f"only {row['stock']} in stock, cannot remove {-delta}")
    conn.execute("UPDATE products SET stock = ? WHERE id = ?", (new_stock, product_id))
    conn.execute(
        "INSERT INTO stock_adjustments (product_id, user_id, delta, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (product_id, user_id, delta, reason.strip(), (now or utcnow()).isoformat()),
    )
    return new_stock


def import_stock_counts(conn: sqlite3.Connection, rows: Iterable[dict]) -> int:
    """Set stock levels from a stock count: rows with "sku" and "quantity".

    Raises ValueError naming the first invalid line. Returns the number of
    products updated.
    """
    updated = 0
    for line_no, row in enumerate(rows, start=2):  # line 1 is the CSV header
        sku = (row.get("sku") or "").strip().upper()
        try:
            quantity = int(row.get("quantity") or "")
        except ValueError:
            raise ValueError(f"line {line_no}: quantity must be a whole number") from None
        if quantity < 0:
            raise ValueError(f"line {line_no}: quantity cannot be negative")
        cur = conn.execute("UPDATE products SET stock = ? WHERE sku = ?", (quantity, sku))
        if cur.rowcount == 0:
            raise ValueError(f"line {line_no}: unknown SKU {sku!r}")
        updated += 1
    return updated
