"""Orders and checkout."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from . import catalog, discounts, inventory
from .db import utcnow


class CheckoutError(Exception):
    """The order cannot be placed as requested."""


@dataclass(frozen=True)
class OrderItem:
    product_id: int
    product_name: str
    unit_price_cents: int
    quantity: int

    @property
    def line_total_cents(self) -> int:
        return self.unit_price_cents * self.quantity


@dataclass(frozen=True)
class Order:
    id: int
    user_id: int
    status: str
    subtotal_cents: int
    discount_cents: int
    total_cents: int
    discount_code: str | None
    created_at: datetime
    items: tuple[OrderItem, ...]


def _load_items(conn: sqlite3.Connection, order_id: int) -> tuple[OrderItem, ...]:
    rows = conn.execute(
        "SELECT product_id, product_name, unit_price_cents, quantity "
        "FROM order_items WHERE order_id = ? ORDER BY id",
        (order_id,),
    ).fetchall()
    return tuple(
        OrderItem(row["product_id"], row["product_name"], row["unit_price_cents"], row["quantity"])
        for row in rows
    )


def _from_row(conn: sqlite3.Connection, row: sqlite3.Row) -> Order:
    return Order(
        id=row["id"],
        user_id=row["user_id"],
        status=row["status"],
        subtotal_cents=row["subtotal_cents"],
        discount_cents=row["discount_cents"],
        total_cents=row["total_cents"],
        discount_code=row["discount_code"],
        created_at=datetime.fromisoformat(row["created_at"]),
        items=_load_items(conn, row["id"]),
    )


def place_order(
    conn: sqlite3.Connection,
    user_id: int,
    items: Iterable[tuple[int, int]],
    discount_code: str | None = None,
    now: datetime | None = None,
) -> Order:
    """Place an order for (product_id, quantity) pairs at current prices.

    Stock is reserved and the discount code is used up in one transaction,
    so a checkout that fails part-way leaves nothing behind.
    """
    items = list(items)
    if not items:
        raise CheckoutError("an order needs at least one item")
    now = now or utcnow()

    with conn:
        lines = []
        for product_id, quantity in items:
            if quantity < 1:
                raise CheckoutError("quantity must be at least 1")
            product = catalog.get_product(conn, product_id)
            if product is None or not product.active:
                raise CheckoutError(f"product {product_id} is not available")
            try:
                inventory.reserve(conn, product_id, quantity)
            except inventory.OutOfStock:
                raise CheckoutError(f"not enough stock for {product.name}") from None
            lines.append((product, quantity))

        subtotal = sum(product.price_cents * quantity for product, quantity in lines)
        discount = 0
        code_text = None
        if discount_code:
            code = discounts.find_code(conn, discount_code)
            if not discounts.check_code(code, subtotal, now.date()):
                raise CheckoutError("discount code is not valid for this order")
            discount = discounts.discount_amount(code, subtotal)
            discounts.record_use(conn, code.id)
            code_text = code.code

        cur = conn.execute(
            "INSERT INTO orders "
            "(user_id, status, subtotal_cents, discount_cents, total_cents, discount_code, created_at) "
            "VALUES (?, 'pending', ?, ?, ?, ?, ?)",
            (user_id, subtotal, discount, subtotal - discount, code_text, now.isoformat()),
        )
        order_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO order_items (order_id, product_id, product_name, unit_price_cents, quantity) "
            "VALUES (?, ?, ?, ?, ?)",
            [(order_id, p.id, p.name, p.price_cents, qty) for p, qty in lines],
        )
    return get_order(conn, order_id)


def get_order(conn: sqlite3.Connection, order_id: int) -> Order | None:
    row = conn.execute(
        "SELECT id, user_id, status, subtotal_cents, discount_cents, total_cents, discount_code, created_at "
        "FROM orders WHERE id = ?",
        (order_id,),
    ).fetchone()
    return _from_row(conn, row) if row else None


def list_orders(conn: sqlite3.Connection, user_id: int, limit: int = 20) -> list[Order]:
    """The user's most recent orders, newest first."""
    rows = conn.execute(
        "SELECT id, user_id, status, subtotal_cents, discount_cents, total_cents, discount_code, created_at "
        "FROM orders WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    return [_from_row(conn, row) for row in rows]


def mark_shipped(conn: sqlite3.Connection, order_id: int) -> bool:
    """Move a pending order to shipped. Returns False if it wasn't pending."""
    cur = conn.execute(
        "UPDATE orders SET status = 'shipped' WHERE id = ? AND status = 'pending'", (order_id,)
    )
    return cur.rowcount == 1


def cancel_order(conn: sqlite3.Connection, order_id: int) -> bool:
    """Cancel a pending order and put its items back into stock.

    Like place_order this runs in its own transaction. Returns False if the
    order was no longer pending.
    """
    try:
        cur = conn.execute(
            "UPDATE orders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
            (order_id,),
        )
        cancelled = cur.rowcount == 1
        if cancelled:
            for item in _load_items(conn, order_id):
                inventory.release(conn, item.product_id, item.quantity)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return cancelled
