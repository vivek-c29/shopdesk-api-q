"""Request-level operations used by the HTTP layer.

Every public method takes the caller's API token first, checks who they are
and what they may do, and returns plain dicts that can be sent as JSON.
"""

import os
import sqlite3
from collections.abc import Callable
from datetime import date, datetime

from . import auth, catalog, discounts, inventory, orders, reports
from .db import utcnow


class ServiceError(Exception):
    status = 500


class BadRequest(ServiceError):
    status = 400


class Unauthorized(ServiceError):
    status = 401


class Forbidden(ServiceError):
    status = 403


class NotFound(ServiceError):
    status = 404


class Conflict(ServiceError):
    status = 409


def product_to_dict(product: catalog.Product) -> dict:
    return {
        "id": product.id,
        "sku": product.sku,
        "name": product.name,
        "price_cents": product.price_cents,
        "price": catalog.format_cents(product.price_cents),
        "stock": product.stock,
        "active": product.active,
    }


def order_to_dict(order: orders.Order) -> dict:
    return {
        "id": order.id,
        "status": order.status,
        "subtotal_cents": order.subtotal_cents,
        "discount_cents": order.discount_cents,
        "total_cents": order.total_cents,
        "discount_code": order.discount_code,
        "created_at": order.created_at.isoformat(),
        "items": [
            {
                "product_id": item.product_id,
                "name": item.product_name,
                "unit_price_cents": item.unit_price_cents,
                "quantity": item.quantity,
            }
            for item in order.items
        ],
    }


def discount_to_dict(code: discounts.DiscountCode) -> dict:
    return {
        "code": code.code,
        "percent_off": code.percent_off,
        "expires_on": code.expires_on.isoformat(),
        "max_uses": code.max_uses,
        "times_used": code.times_used,
        "min_subtotal_cents": code.min_subtotal_cents,
        "active": code.active,
    }


def parse_items(items: list[dict]) -> list[tuple[int, int]]:
    """Turn [{"product_id": 1, "quantity": 2}, ...] into (id, quantity) pairs."""
    if not items:
        raise BadRequest("at least one item is required")
    parsed = []
    for item in items:
        try:
            product_id = int(item["product_id"])
            quantity = int(item.get("quantity", 1))
        except (KeyError, TypeError, ValueError):
            raise BadRequest("each item needs a numeric product_id and quantity") from None
        if quantity < 1:
            raise BadRequest("quantity must be at least 1")
        parsed.append((product_id, quantity))
    return parsed


class ShopService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        now: Callable[[], datetime] = utcnow,
        report_dir: str | os.PathLike | None = None,
    ):
        self.conn = conn
        self.now = now
        self.report_dir = os.fspath(report_dir or "reports")

    def _user(self, token: str) -> auth.User:
        try:
            return auth.authenticate(self.conn, token, now=self.now())
        except auth.AuthError as exc:
            raise Unauthorized(str(exc)) from exc

    def _staff(self, token: str) -> auth.User:
        user = self._user(token)
        if not user.is_staff:
            raise Forbidden("staff only")
        return user

    # Catalogue

    def list_products(self, token: str) -> list[dict]:
        self._user(token)
        return [product_to_dict(p) for p in catalog.list_products(self.conn)]

    def create_product(
        self, token: str, sku: str, name: str, price_cents: int, stock: int = 0
    ) -> dict:
        self._staff(token)
        try:
            with self.conn:
                product = catalog.create_product(self.conn, sku, name, price_cents, stock)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise Conflict(f"a product with sku {sku.strip().upper()} already exists") from exc
        return product_to_dict(product)

    def set_price(self, token: str, product_id: int, price_cents: int) -> dict:
        self._staff(token)
        try:
            with self.conn:
                updated = catalog.set_price(self.conn, product_id, price_cents)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        if not updated:
            raise NotFound("product not found")
        return product_to_dict(catalog.get_product(self.conn, product_id))

    def set_active(self, token: str, product_id: int, active: bool) -> dict:
        self._staff(token)
        with self.conn:
            updated = catalog.set_active(self.conn, product_id, active)
        if not updated:
            raise NotFound("product not found")
        return product_to_dict(catalog.get_product(self.conn, product_id))

    def delete_product(self, token: str, product_id: int) -> None:
        self._staff(token)
        with self.conn:
            deleted = catalog.delete_product(self.conn, product_id)
        if not deleted:
            raise NotFound("product not found")

    def receive_stock(self, token: str, product_id: int, quantity: int) -> dict:
        self._staff(token)
        if quantity < 1:
            raise BadRequest("quantity must be at least 1")
        if catalog.get_product(self.conn, product_id) is None:
            raise NotFound("product not found")
        with self.conn:
            inventory.release(self.conn, product_id, quantity)
        return {"product_id": product_id, "stock": inventory.stock_level(self.conn, product_id)}

    # Orders

    def place_order(
        self, token: str, items: list[dict], discount_code: str | None = None
    ) -> dict:
        user = self._user(token)
        lines = parse_items(items)
        try:
            order = orders.place_order(self.conn, user.id, lines, discount_code, now=self.now())
        except orders.CheckoutError as exc:
            raise BadRequest(str(exc)) from exc
        return order_to_dict(order)

    def my_orders(self, token: str) -> list[dict]:
        user = self._user(token)
        return [order_to_dict(o) for o in orders.list_orders(self.conn, user.id)]

    def get_order(self, token: str, order_id: int) -> dict:
        user = self._user(token)
        order = orders.get_order(self.conn, order_id)
        if order is None or order.user_id != user.id:
            raise NotFound("order not found")
        return order_to_dict(order)

    def ship_order(self, token: str, order_id: int) -> dict:
        self._staff(token)
        with self.conn:
            shipped = orders.mark_shipped(self.conn, order_id)
        order = orders.get_order(self.conn, order_id)
        if order is None:
            raise NotFound("order not found")
        if not shipped:
            raise Conflict("only pending orders can be shipped")
        return order_to_dict(order)

    # Discounts

    def create_discount_code(
        self,
        token: str,
        code: str,
        percent_off: int,
        expires_on: date,
        max_uses: int,
        min_subtotal_cents: int = 0,
    ) -> dict:
        self._staff(token)
        try:
            with self.conn:
                created = discounts.create_code(
                    self.conn, code, percent_off, expires_on, max_uses, min_subtotal_cents
                )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise Conflict(f"code {discounts.normalize(code)} already exists") from exc
        return discount_to_dict(created)

    # Reports

    def generate_sales_report(
        self, token: str, start: str, end: str, group_by: str = "day"
    ) -> dict:
        """Write a sales report CSV into report_dir and return its name."""
        self._staff(token)
        try:
            start_date = date.fromisoformat(start)
            end_date = date.fromisoformat(end)
            rows = reports.sales_summary(self.conn, start_date, end_date, group_by)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        name = f"sales-{group_by}-{start_date}-{end_date}.csv"
        os.makedirs(self.report_dir, exist_ok=True)
        with open(os.path.join(self.report_dir, name), "w", encoding="utf-8", newline="") as f:
            f.write(reports.to_csv(rows))
        return {"name": name, "rows": len(rows)}

    def list_reports(self, token: str) -> list[str]:
        self._staff(token)
        if not os.path.isdir(self.report_dir):
            return []
        return sorted(n for n in os.listdir(self.report_dir) if n.endswith(".csv"))

    def download_report(self, token: str, name: str) -> str:
        """Contents of a report created earlier by generate_sales_report."""
        self._staff(token)
        path = os.path.join(self.report_dir, name)
        if not os.path.isfile(path):
            raise NotFound("report not found")
        with open(path, encoding="utf-8") as f:
            return f.read()
