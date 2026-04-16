"""Waitlist repository — лист ожидания (stage 4.1)."""

from __future__ import annotations

from datetime import datetime

import aiosqlite

from database.connection import DB_PATH
from domain.enums import WaitlistStatus


async def create_waitlist_entry(
    client_id: int,
    telegram_user_id: int,
    service_id: int,
    master_id: int,
    desired_date: str,
) -> int | None:
    """Insert a new active waitlist entry. Returns id or None on duplicate."""
    now = datetime.now().isoformat(timespec="seconds")
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                """INSERT INTO waitlist
                   (client_id, telegram_user_id, service_id, master_id,
                    desired_date, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    client_id,
                    telegram_user_id,
                    service_id,
                    master_id,
                    desired_date,
                    WaitlistStatus.ACTIVE.value,
                    now,
                ),
            )
            await db.commit()
            return cur.lastrowid
    except aiosqlite.IntegrityError:
        return None


async def find_existing_active(
    client_id: int,
    service_id: int,
    master_id: int,
    desired_date: str,
) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT * FROM waitlist
               WHERE client_id = ? AND service_id = ? AND master_id = ?
                 AND desired_date = ? AND status IN (?, ?)""",
            (
                client_id,
                service_id,
                master_id,
                desired_date,
                WaitlistStatus.ACTIVE.value,
                WaitlistStatus.OFFERED.value,
            ),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def list_active_for_client(telegram_user_id: int) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT w.*, s.name AS service_name, m.name AS master_name
               FROM waitlist w
               JOIN services s ON s.id = w.service_id
               JOIN masters  m ON m.id = w.master_id
               WHERE w.telegram_user_id = ?
                 AND w.status IN (?, ?)
               ORDER BY w.desired_date, w.created_at""",
            (
                telegram_user_id,
                WaitlistStatus.ACTIVE.value,
                WaitlistStatus.OFFERED.value,
            ),
        )
        return [dict(r) for r in await cur.fetchall()]


async def cancel_waitlist_entry(entry_id: int, telegram_user_id: int) -> bool:
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE waitlist
               SET status = ?, cancelled_at = ?
               WHERE id = ? AND telegram_user_id = ?
                 AND status IN (?, ?)""",
            (
                WaitlistStatus.CANCELLED.value,
                now,
                entry_id,
                telegram_user_id,
                WaitlistStatus.ACTIVE.value,
                WaitlistStatus.OFFERED.value,
            ),
        )
        await db.commit()
        return cur.rowcount > 0


async def list_due_entries_for_processing() -> list[dict]:
    """Active entries with desired_date >= today, ordered by created_at ASC."""
    today = datetime.now().date().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT w.*, s.name AS service_name,
                      s.duration_minutes, m.name AS master_name
               FROM waitlist w
               JOIN services s ON s.id = w.service_id
               JOIN masters  m ON m.id = w.master_id
               WHERE w.status = ? AND w.desired_date >= ?
               ORDER BY w.created_at ASC""",
            (WaitlistStatus.ACTIVE.value, today),
        )
        return [dict(r) for r in await cur.fetchall()]


async def mark_offered(
    entry_id: int,
    start_time: str,
    end_time: str,
    expires_at: str,
) -> bool:
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE waitlist
               SET status = ?, offered_start_time = ?, offered_end_time = ?,
                   offered_at = ?, expires_at = ?
               WHERE id = ? AND status = ?""",
            (
                WaitlistStatus.OFFERED.value,
                start_time,
                end_time,
                now,
                expires_at,
                entry_id,
                WaitlistStatus.ACTIVE.value,
            ),
        )
        await db.commit()
        return cur.rowcount > 0


async def mark_expired_offers() -> list[dict]:
    """Expire overdue offers → re-queue as active with created_at = now."""
    now_iso = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT * FROM waitlist
               WHERE status = ? AND expires_at IS NOT NULL AND expires_at <= ?""",
            (WaitlistStatus.OFFERED.value, now_iso),
        )
        expired = [dict(r) for r in await cur.fetchall()]

        if expired:
            await db.execute(
                """UPDATE waitlist
                   SET status = ?,
                       offered_start_time = NULL,
                       offered_end_time = NULL,
                       offered_at = NULL,
                       expires_at = NULL,
                       created_at = ?
                   WHERE status = ? AND expires_at IS NOT NULL AND expires_at <= ?""",
                (
                    WaitlistStatus.ACTIVE.value,
                    now_iso,
                    WaitlistStatus.OFFERED.value,
                    now_iso,
                ),
            )
            await db.commit()

        return expired


async def expire_past_date_entries() -> int:
    """Mark active entries for past dates as expired. Returns count."""
    today = datetime.now().date().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE waitlist SET status = ?
               WHERE status = ? AND desired_date < ?""",
            (WaitlistStatus.EXPIRED.value, WaitlistStatus.ACTIVE.value, today),
        )
        await db.commit()
        return cur.rowcount


async def get_entry_by_id(entry_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """SELECT w.*, s.name AS service_name,
                      s.duration_minutes, m.name AS master_name
               FROM waitlist w
               JOIN services s ON s.id = w.service_id
               JOIN masters  m ON m.id = w.master_id
               WHERE w.id = ?""",
            (entry_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def has_active_offer_for_slot(
    master_id: int,
    desired_date: str,
    start_time: str,
) -> bool:
    now_iso = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """SELECT 1 FROM waitlist
               WHERE master_id = ? AND desired_date = ?
                 AND offered_start_time = ?
                 AND status = ? AND expires_at > ?
               LIMIT 1""",
            (
                master_id,
                desired_date,
                start_time,
                WaitlistStatus.OFFERED.value,
                now_iso,
            ),
        )
        return await cur.fetchone() is not None


async def accept_offer_atomic(entry_id: int) -> dict | None:
    """Atomically transition offered → accepted. Returns entry or None."""
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """UPDATE waitlist
               SET status = ?, accepted_at = ?
               WHERE id = ? AND status = ? AND expires_at > ?
               RETURNING *""",
            (
                WaitlistStatus.ACCEPTED.value,
                now,
                entry_id,
                WaitlistStatus.OFFERED.value,
                now,
            ),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        await db.commit()
        return dict(row)


async def reactivate_entry(entry_id: int) -> bool:
    """Revert offered/accepted entry back to active (e.g. slot taken by someone else)."""
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """UPDATE waitlist
               SET status = ?,
                   offered_start_time = NULL,
                   offered_end_time = NULL,
                   offered_at = NULL,
                   expires_at = NULL,
                   accepted_at = NULL,
                   created_at = ?
               WHERE id = ? AND status IN (?, ?)""",
            (
                WaitlistStatus.ACTIVE.value,
                now,
                entry_id,
                WaitlistStatus.OFFERED.value,
                WaitlistStatus.ACCEPTED.value,
            ),
        )
        await db.commit()
        return cur.rowcount > 0
