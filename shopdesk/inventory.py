"""Stock levels."""

import sqlite3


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


def low_stock(conn: sqlite3.Connection, threshold: int, target_level: int) -> list[dict]:
    """Active products with stock at or below threshold, lowest stock first.

    Each row also has reorder_quantity: how many units to order to bring the
    product back up to target_level.
    """
    if threshold < 0:
        raise ValueError("threshold cannot be negative")
    if target_level <= threshold:
        raise ValueError("target_level must be above the threshold")
    rows = conn.execute(
        "SELECT id, sku, name, stock FROM products "
        "WHERE active = 1 AND stock <= ? "
        "ORDER BY stock, sku",
        (threshold,),
    ).fetchall()
    return [{**dict(row), "reorder_quantity": target_level - row["stock"]} for row in rows]


def receive_delivery(conn: sqlite3.Connection, lines: list[tuple[int, int]]) -> dict[int, int]:
    """Add each (product_id, quantity) line to stock; return {product_id: new stock}.

    Raises LookupError for an unknown product. Run it inside a transaction so
    that a rejected delivery leaves every stock level as it was.
    """
    for product_id, quantity in lines:
        if quantity < 1:
            raise ValueError("quantity must be at least 1")
        cur = conn.execute(
            "UPDATE products SET stock = stock + ? WHERE id = ?", (quantity, product_id)
        )
        if cur.rowcount == 0:
            raise LookupError(f"no product with id {product_id}")
    return {product_id: stock_level(conn, product_id) for product_id, _ in lines}
