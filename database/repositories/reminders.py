import aiosqlite
from datetime import datetime, timezone

from database.connection import DB_PATH


async def was_reminder_sent(booking_id: int, reminder_type: str) -> bool:
    """True, если для этой записи уже есть успешное напоминание данного типа."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM reminders_log "
            "WHERE booking_id = ? AND reminder_type = ? AND status = 'sent' "
            "LIMIT 1",
            (booking_id, reminder_type),
        )
        return await cur.fetchone() is not None


async def log_reminder(
    booking_id: int,
    reminder_type: str,
    scheduled_for: str,
    status: str,
) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO reminders_log "
            "(booking_id, reminder_type, scheduled_for, sent_at, status) "
            "VALUES (?, ?, ?, ?, ?)",
            (booking_id, reminder_type, scheduled_for, now, status),
        )
        await db.commit()


async def list_sent_types_for_bookings(
    booking_ids: list[int],
) -> dict[int, set[str]]:
    """Батч-проверка: какие типы напоминаний уже отправлены (status='sent')."""
    if not booking_ids:
        return {}
    placeholders = ",".join("?" for _ in booking_ids)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT booking_id, reminder_type FROM reminders_log "
            f"WHERE booking_id IN ({placeholders}) AND status = 'sent'",
            booking_ids,
        )
        rows = await cur.fetchall()
    result: dict[int, set[str]] = {}
    for bid, rtype in rows:
        result.setdefault(bid, set()).add(rtype)
    return result
