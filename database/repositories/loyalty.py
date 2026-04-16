import aiosqlite
from datetime import datetime, timezone
from typing import Any

from database.connection import DB_PATH
from domain.enums import LoyaltyReason

_ALLOWED_REASONS = frozenset(r.value for r in LoyaltyReason)


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_reason(reason: str) -> None:
    if reason not in _ALLOWED_REASONS:
        raise ValueError(f"Invalid loyalty reason: {reason!r}")


async def get_client_balance(client_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT loyalty_points FROM clients WHERE id = ?", (client_id,),
        )
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def list_client_loyalty_history(
    client_id: int, limit: int = 20,
) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT id, points_delta, reason, balance_after, booking_id, created_at
               FROM loyalty_transactions
               WHERE client_id = ?
               ORDER BY id DESC
               LIMIT ?""",
            (client_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def has_completed_reward_for_booking(booking_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """SELECT 1 FROM loyalty_transactions
               WHERE booking_id = ? AND reason = ?
               LIMIT 1""",
            (booking_id, LoyaltyReason.BOOKING_COMPLETED_REWARD.value),
        )
        return await cur.fetchone() is not None


async def add_transaction(
    client_id: int,
    delta: int,
    reason: str,
    booking_id: int | None = None,
) -> tuple[bool, str, int | None]:
    """Append loyalty row and update clients.loyalty_points. Returns (ok, message, new_balance).

    For subtract paths, balance is not allowed below zero.
    """
    _validate_reason(reason)
    if delta == 0:
        return False, "Сумма не может быть нулём", None

    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "SELECT loyalty_points FROM clients WHERE id = ?", (client_id,),
        )
        row = await cur.fetchone()
        if not row:
            await db.rollback()
            return False, "Клиент не найден", None
        balance = int(row[0])
        new_balance = balance + delta
        if new_balance < 0:
            await db.rollback()
            return False, "Недостаточно бонусов", None

        await db.execute(
            "UPDATE clients SET loyalty_points = ? WHERE id = ?",
            (new_balance, client_id),
        )
        await db.execute(
            """INSERT INTO loyalty_transactions
               (client_id, booking_id, points_delta, reason, created_at, balance_after)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (client_id, booking_id, delta, reason, now, new_balance),
        )
        await db.commit()
    return True, "OK", new_balance


async def reward_for_completed_booking(
    client_id: int, booking_id: int, amount: int,
) -> tuple[bool, str]:
    """Idempotent bonus for a completed visit. Uses same transaction as guard + insert."""
    if amount <= 0:
        return False, "amount must be positive"
    _validate_reason(LoyaltyReason.BOOKING_COMPLETED_REWARD.value)

    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """SELECT 1 FROM loyalty_transactions
               WHERE booking_id = ? AND reason = ?
               LIMIT 1""",
            (booking_id, LoyaltyReason.BOOKING_COMPLETED_REWARD.value),
        )
        if await cur.fetchone():
            await db.commit()
            return True, "already_rewarded"

        cur = await db.execute(
            "SELECT loyalty_points FROM clients WHERE id = ?", (client_id,),
        )
        row = await cur.fetchone()
        if not row:
            await db.rollback()
            return False, "client_not_found"

        balance = int(row[0])
        new_balance = balance + amount

        await db.execute(
            "UPDATE clients SET loyalty_points = ? WHERE id = ?",
            (new_balance, client_id),
        )
        await db.execute(
            """INSERT INTO loyalty_transactions
               (client_id, booking_id, points_delta, reason, created_at, balance_after)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                client_id,
                booking_id,
                amount,
                LoyaltyReason.BOOKING_COMPLETED_REWARD.value,
                now,
                new_balance,
            ),
        )
        await db.commit()
    return True, "OK"
