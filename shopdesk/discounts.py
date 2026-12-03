"""Percentage discount codes."""

import sqlite3
from dataclasses import dataclass
from datetime import date

from .catalog import format_cents


@dataclass(frozen=True)
class DiscountCode:
    id: int
    code: str
    percent_off: int
    expires_on: date
    max_uses: int
    times_used: int
    min_subtotal_cents: int
    active: bool


def normalize(code: str) -> str:
    return code.strip().upper()


def _from_row(row: sqlite3.Row) -> DiscountCode:
    return DiscountCode(
        id=row["id"],
        code=row["code"],
        percent_off=row["percent_off"],
        expires_on=date.fromisoformat(row["expires_on"]),
        max_uses=row["max_uses"],
        times_used=row["times_used"],
        min_subtotal_cents=row["min_subtotal_cents"],
        active=bool(row["active"]),
    )


def create_code(
    conn: sqlite3.Connection,
    code: str,
    percent_off: int,
    expires_on: date,
    max_uses: int,
    min_subtotal_cents: int = 0,
) -> DiscountCode:
    code = normalize(code)
    if not code:
        raise ValueError("code is required")
    if not 1 <= percent_off <= 100:
        raise ValueError("percent_off must be between 1 and 100")
    if max_uses < 1:
        raise ValueError("max_uses must be at least 1")
    if min_subtotal_cents < 0:
        raise ValueError("min_subtotal_cents cannot be negative")
    conn.execute(
        "INSERT INTO discount_codes (code, percent_off, expires_on, max_uses, min_subtotal_cents) "
        "VALUES (?, ?, ?, ?, ?)",
        (code, percent_off, expires_on.isoformat(), max_uses, min_subtotal_cents),
    )
    return find_code(conn, code)


def find_code(conn: sqlite3.Connection, code: str) -> DiscountCode | None:
    row = conn.execute(
        "SELECT id, code, percent_off, expires_on, max_uses, times_used, min_subtotal_cents, active "
        "FROM discount_codes WHERE code = ?",
        (normalize(code),),
    ).fetchone()
    return _from_row(row) if row else None


def check_code(
    code: DiscountCode | None, subtotal_cents: int, today: date
) -> tuple[bool, str]:
    """Check whether the code can be used on an order with this subtotal.

    Returns (True, "") if it can, otherwise (False, reason) where reason can be
    shown to the customer. Codes are valid through their expiry date, can be
    used max_uses times in total, and only apply to orders of at least
    min_subtotal_cents.
    """
    if code is None or not code.active:
        return False, "That code isn't recognised."
    if code.expires_on < today:
        return False, f"That code expired on {code.expires_on.isoformat()}."
    if code.times_used > code.max_uses:
        return False, "That code has already been fully redeemed."
    if subtotal_cents < code.min_subtotal_cents:
        needed = format_cents(code.min_subtotal_cents)
        return False, f"That code needs an order of at least {needed}."
    return True, ""


def discount_amount(code: DiscountCode, subtotal_cents: int) -> int:
    """Discount in cents, rounded down to a whole cent."""
    return subtotal_cents * code.percent_off // 100


def record_use(conn: sqlite3.Connection, code_id: int) -> None:
    conn.execute(
        "UPDATE discount_codes SET times_used = times_used + 1 WHERE id = ?", (code_id,)
    )


def deactivate(conn: sqlite3.Connection, code: str) -> bool:
    cur = conn.execute(
        "UPDATE discount_codes SET active = 0 WHERE code = ?", (normalize(code),)
    )
    return cur.rowcount == 1
