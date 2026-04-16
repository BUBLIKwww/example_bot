import aiosqlite
from datetime import datetime, timezone
from typing import Any

from database.connection import DB_PATH
from domain.enums import BookingStatus, ConfirmationStatus


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def list_active_intervals(
    master_id: int,
    booking_date: str,
    exclude_booking_id: int | None = None,
) -> list[tuple[str, str]]:
    """Занятые интервалы (начало, конец) для проверки пересечений."""
    sql = """
        SELECT start_time, end_time FROM bookings
        WHERE master_id = ? AND booking_date = ?
          AND status IN (?, ?, ?)
    """
    params: list[Any] = [
        master_id,
        booking_date,
        BookingStatus.CONFIRMED.value,
        BookingStatus.PENDING_CONFIRMATION.value,
        BookingStatus.AWAITING_PAYMENT.value,
    ]
    if exclude_booking_id:
        sql += " AND id != ?"
        params.append(exclude_booking_id)
    sql += " ORDER BY start_time"
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(sql, params)
        rows = await cur.fetchall()
        return [(r[0], r[1]) for r in rows]


async def create_booking(
    client_id: int,
    master_id: int,
    service_id: int,
    booking_date: str,
    start_time: str,
    end_time: str,
    duration_minutes: int,
    status: BookingStatus = BookingStatus.PENDING_CONFIRMATION,
) -> int:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO bookings (
                client_id, master_id, service_id, booking_date, start_time, end_time,
                duration_minutes, status, confirmation_status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                client_id,
                master_id,
                service_id,
                booking_date,
                start_time,
                end_time,
                duration_minutes,
                status.value,
                ConfirmationStatus.PENDING.value,
                now,
            ),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        booking_id = (await cur.fetchone())[0]
        history_action = (
            "created_awaiting_payment"
            if status == BookingStatus.AWAITING_PAYMENT
            else "created"
        )
        await db.execute(
            """
            INSERT INTO booking_history (booking_id, action, details, created_at)
            VALUES (?, ?, NULL, ?)
            """,
            (booking_id, history_action, now),
        )
        await db.commit()
        return booking_id


async def confirm_booking_by_telegram_user(booking_id: int, telegram_user_id: int) -> bool:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings SET status = ?, confirmation_status = ?
            WHERE id = ?
              AND client_id = (SELECT id FROM clients WHERE telegram_user_id = ?)
              AND status = ?
              AND confirmation_status = ?
            """,
            (
                BookingStatus.CONFIRMED.value,
                ConfirmationStatus.CONFIRMED.value,
                booking_id,
                telegram_user_id,
                BookingStatus.PENDING_CONFIRMATION.value,
                ConfirmationStatus.PENDING.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            """
            INSERT INTO booking_history (booking_id, action, details, created_at)
            VALUES (?, 'client_confirmed', NULL, ?)
            """,
            (booking_id, now),
        )
        await db.commit()
        return True


async def cancel_booking_for_telegram_user(booking_id: int, telegram_user_id: int) -> bool:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings
            SET status = ?, confirmation_status = ?, cancelled_at = ?
            WHERE id = ?
              AND client_id = (SELECT id FROM clients WHERE telegram_user_id = ?)
              AND status IN (?, ?, ?)
            """,
            (
                BookingStatus.CANCELLED.value,
                ConfirmationStatus.CANCELLED.value,
                now,
                booking_id,
                telegram_user_id,
                BookingStatus.CONFIRMED.value,
                BookingStatus.PENDING_CONFIRMATION.value,
                BookingStatus.AWAITING_PAYMENT.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            """
            INSERT INTO booking_history (booking_id, action, details, created_at)
            VALUES (?, 'cancelled', NULL, ?)
            """,
            (booking_id, now),
        )
        await db.commit()
        return True


async def auto_cancel_booking(booking_id: int) -> bool:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings
            SET status = ?, confirmation_status = ?, cancelled_at = ?
            WHERE id = ? AND status = ? AND confirmation_status = ?
            """,
            (
                BookingStatus.CANCELLED.value,
                ConfirmationStatus.EXPIRED.value,
                now,
                booking_id,
                BookingStatus.PENDING_CONFIRMATION.value,
                ConfirmationStatus.PENDING.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            """
            INSERT INTO booking_history (booking_id, action, details, created_at)
            VALUES (?, 'auto_cancelled_unconfirmed', NULL, ?)
            """,
            (booking_id, now),
        )
        await db.commit()
        return True


async def list_pending_unconfirmed() -> list[dict[str, Any]]:
    """Все записи со статусом pending_confirmation / pending — для проверки дедлайна."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.booking_date, b.start_time,
                   s.name AS service_name, m.name AS master_name,
                   c.telegram_user_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.status = ?
              AND b.confirmation_status = ?
            """,
            (
                BookingStatus.PENDING_CONFIRMATION.value,
                ConfirmationStatus.PENDING.value,
            ),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def count_active_future_bookings(telegram_user_id: int) -> int:
    """Count active bookings (awaiting_payment/pending_confirmation/confirmed) in the future."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT COUNT(*) FROM bookings b
            JOIN clients c ON c.id = b.client_id
            WHERE c.telegram_user_id = ?
              AND b.status IN (?, ?, ?)
              AND (b.booking_date || ' ' || b.start_time) > ?
            """,
            (
                telegram_user_id,
                BookingStatus.AWAITING_PAYMENT.value,
                BookingStatus.PENDING_CONFIRMATION.value,
                BookingStatus.CONFIRMED.value,
                now_str,
            ),
        )
        row = await cur.fetchone()
        return row[0]


async def list_confirmed_upcoming() -> list[dict[str, Any]]:
    """Подтверждённые будущие записи (для напоминаний)."""
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.booking_date, b.start_time,
                   s.name AS service_name, m.name AS master_name,
                   c.telegram_user_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.status = ?
              AND b.confirmation_status = ?
              AND b.booking_date >= ?
            """,
            (
                BookingStatus.CONFIRMED.value,
                ConfirmationStatus.CONFIRMED.value,
                today,
            ),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def list_active_for_telegram_user(
    telegram_user_id: int,
) -> list[tuple[int, str, str, str, str, str, str]]:
    """(booking_id, service_name, booking_date, start_time, master_name, confirmation_status, status)"""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT b.id, s.name, b.booking_date, b.start_time,
                   m.name, b.confirmation_status, b.status
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE c.telegram_user_id = ?
              AND b.status IN (?, ?, ?)
            ORDER BY b.booking_date, b.start_time
            """,
            (
                telegram_user_id,
                BookingStatus.AWAITING_PAYMENT.value,
                BookingStatus.CONFIRMED.value,
                BookingStatus.PENDING_CONFIRMATION.value,
            ),
        )
        rows = await cur.fetchall()
        return [(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows]


async def get_booking_for_telegram_user(
    booking_id: int, telegram_user_id: int,
) -> tuple[int, str, str, str, str, str] | None:
    """Одна запись по ID для показа деталей после подтверждения."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT b.id, s.name, b.booking_date, b.start_time,
                   m.name, b.confirmation_status
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.id = ? AND c.telegram_user_id = ?
              AND b.status IN (?, ?)
            """,
            (
                booking_id,
                telegram_user_id,
                BookingStatus.CONFIRMED.value,
                BookingStatus.PENDING_CONFIRMATION.value,
            ),
        )
        row = await cur.fetchone()
        return tuple(row) if row else None


# --------------- admin helpers ---------------

_ALLOWED_TRANSITIONS: dict[BookingStatus, set[BookingStatus]] = {
    BookingStatus.AWAITING_PAYMENT: {
        BookingStatus.CANCELLED,
    },
    BookingStatus.PENDING_CONFIRMATION: {
        BookingStatus.CONFIRMED,
        BookingStatus.CANCELLED,
        BookingStatus.NO_SHOW,
    },
    BookingStatus.CONFIRMED: {
        BookingStatus.COMPLETED,
        BookingStatus.CANCELLED,
        BookingStatus.NO_SHOW,
    },
}

_ACTION_LABELS: dict[BookingStatus, str] = {
    BookingStatus.COMPLETED: "admin_completed",
    BookingStatus.CANCELLED: "admin_cancelled",
    BookingStatus.NO_SHOW: "admin_no_show",
}


async def list_bookings_for_date(
    target_date: str,
    master_id: int | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    where = "b.booking_date = ?"
    params: list[Any] = [target_date]
    if master_id:
        where += " AND b.master_id = ?"
        params.append(master_id)
    if status:
        where += " AND b.status = ?"
        params.append(status)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT b.id, b.start_time, b.status, b.confirmation_status,
                   s.name AS service_name, m.id AS master_id,
                   m.name AS master_name,
                   c.full_name AS client_name, c.username AS client_username,
                   c.telegram_user_id, c.id AS client_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE {where}
            ORDER BY b.start_time,
                CASE b.status
                    WHEN 'confirmed' THEN 0
                    WHEN 'pending_confirmation' THEN 1
                    WHEN 'awaiting_payment' THEN 2
                    WHEN 'completed' THEN 3
                    WHEN 'no_show' THEN 4
                    WHEN 'cancelled' THEN 5
                END
            """,
            params,
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_bookings_for_date(target_date: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM bookings WHERE booking_date = ?",
            (target_date,),
        )
        return (await cur.fetchone())[0]


async def list_masters_for_date(
    target_date: str, status: str | None = None,
) -> list[dict[str, Any]]:
    where = "b.booking_date = ?"
    params: list[Any] = [target_date]
    if status:
        where += " AND b.status = ?"
        params.append(status)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT DISTINCT m.id, m.name, m.sort_order
            FROM bookings b
            JOIN masters m ON m.id = b.master_id
            WHERE {where}
            ORDER BY m.sort_order, m.id
            """,
            params,
        )
        return [dict(r) for r in await cur.fetchall()]


async def list_bookings_for_range(
    date_from: str,
    date_to: str,
    master_id: int | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    where = "b.booking_date BETWEEN ? AND ?"
    params: list[Any] = [date_from, date_to]
    if master_id:
        where += " AND b.master_id = ?"
        params.append(master_id)
    if status:
        where += " AND b.status = ?"
        params.append(status)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT b.id, b.booking_date, b.start_time, b.status,
                   b.confirmation_status,
                   s.name AS service_name, m.id AS master_id,
                   m.name AS master_name,
                   c.full_name AS client_name, c.username AS client_username,
                   c.telegram_user_id, c.id AS client_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE {where}
            ORDER BY b.booking_date, b.start_time,
                CASE b.status
                    WHEN 'confirmed' THEN 0
                    WHEN 'pending_confirmation' THEN 1
                    WHEN 'awaiting_payment' THEN 2
                    WHEN 'completed' THEN 3
                    WHEN 'no_show' THEN 4
                    WHEN 'cancelled' THEN 5
                END
            """,
            params,
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_bookings_for_range(date_from: str, date_to: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM bookings WHERE booking_date BETWEEN ? AND ?",
            (date_from, date_to),
        )
        return (await cur.fetchone())[0]


async def list_masters_for_range(
    date_from: str, date_to: str, status: str | None = None,
) -> list[dict[str, Any]]:
    where = "b.booking_date BETWEEN ? AND ?"
    params: list[Any] = [date_from, date_to]
    if status:
        where += " AND b.status = ?"
        params.append(status)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT DISTINCT m.id, m.name, m.sort_order
            FROM bookings b
            JOIN masters m ON m.id = b.master_id
            WHERE {where}
            ORDER BY m.sort_order, m.id
            """,
            params,
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_booking_by_id(booking_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.start_time, b.end_time, b.booking_date,
                   b.status, b.confirmation_status,
                   b.master_id, b.service_id, b.duration_minutes,
                   s.name AS service_name, m.name AS master_name,
                   c.full_name AS client_name, c.username AS client_username,
                   c.telegram_user_id, c.id AS client_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.id = ?
            """,
            (booking_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def admin_set_booking_status(
    booking_id: int, new_status: BookingStatus,
) -> tuple[bool, str, bool]:
    """Returns (success, message, status_changed).

    status_changed is True only if the row was updated (same guard as expected
    previous status), so callers can e.g. award loyalty exactly once.
    """
    bk = await get_booking_by_id(booking_id)
    if not bk:
        return False, "Запись не найдена", False

    current = BookingStatus(bk["status"])
    allowed = _ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        return False, f"Нельзя перевести из «{current.value}» в «{new_status.value}»", False

    now = _now_utc()
    action = _ACTION_LABELS.get(new_status, f"admin_set_{new_status.value}")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA foreign_keys = ON")
        updates = "status = ?"
        params: list[Any] = [new_status.value]

        if new_status == BookingStatus.CANCELLED:
            updates += ", confirmation_status = ?, cancelled_at = ?"
            params.extend([ConfirmationStatus.CANCELLED.value, now])

        params.extend([booking_id, current.value])
        cur = await db.execute(
            f"UPDATE bookings SET {updates} WHERE id = ? AND status = ?", params,
        )
        if cur.rowcount == 0:
            return False, "Статус записи уже изменён. Обновите список.", False

        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) "
            "VALUES (?, ?, NULL, ?)",
            (booking_id, action, now),
        )
        await db.commit()
    return True, "OK", True


async def list_busy_dates(date_from: str, date_to: str) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT booking_date, COUNT(*) AS cnt
            FROM bookings
            WHERE booking_date BETWEEN ? AND ?
            GROUP BY booking_date
            ORDER BY booking_date
            """,
            (date_from, date_to),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_today_stats(target_date: str) -> dict[str, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed,
                SUM(CASE WHEN status = 'pending_confirmation' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'no_show' THEN 1 ELSE 0 END) AS no_show
            FROM bookings WHERE booking_date = ?
            """,
            (target_date,),
        )
        row = await cur.fetchone()
        keys = ("total", "confirmed", "pending", "cancelled", "completed", "no_show")
        return dict(zip(keys, row))


async def has_future_bookings_for_master_service(
    master_id: int, service_id: int,
) -> bool:
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT 1 FROM bookings
            WHERE master_id = ? AND service_id = ?
              AND status IN (?, ?, ?)
              AND booking_date >= ?
            LIMIT 1
            """,
            (
                master_id,
                service_id,
                BookingStatus.AWAITING_PAYMENT.value,
                BookingStatus.PENDING_CONFIRMATION.value,
                BookingStatus.CONFIRMED.value,
                today,
            ),
        )
        return await cur.fetchone() is not None


async def has_future_bookings_for_master_weekday(
    master_id: int, weekday: int,
) -> bool:
    """weekday: 0=Пн … 6=Вс (Python convention)."""
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT 1 FROM bookings
            WHERE master_id = ?
              AND status IN (?, ?, ?)
              AND booking_date >= ?
              AND (CAST(strftime('%w', booking_date) AS INTEGER) + 6) % 7 = ?
            LIMIT 1
            """,
            (
                master_id,
                BookingStatus.AWAITING_PAYMENT.value,
                BookingStatus.PENDING_CONFIRMATION.value,
                BookingStatus.CONFIRMED.value,
                today,
                weekday,
            ),
        )
        return await cur.fetchone() is not None


async def reschedule_booking(
    booking_id: int,
    new_date: str,
    new_start: str,
    new_end: str,
    old_date: str,
    old_start: str,
) -> bool:
    """Update date/time, reset confirmation, log history, clear reminders."""
    now = _now_utc()
    details = f"{old_date} {old_start} → {new_date} {new_start}"
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cur = await db.execute(
                """
                UPDATE bookings
                SET booking_date = ?, start_time = ?, end_time = ?,
                    status = ?, confirmation_status = ?
                WHERE id = ? AND status IN (?, ?)
                """,
                (
                    new_date, new_start, new_end,
                    BookingStatus.PENDING_CONFIRMATION.value,
                    ConfirmationStatus.PENDING.value,
                    booking_id,
                    BookingStatus.CONFIRMED.value,
                    BookingStatus.PENDING_CONFIRMATION.value,
                ),
            )
        except aiosqlite.IntegrityError:
            return False
        if cur.rowcount == 0:
            return False
        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) "
            "VALUES (?, 'admin_rescheduled', ?, ?)",
            (booking_id, details, now),
        )
        await db.execute(
            "DELETE FROM reminders_log WHERE booking_id = ?",
            (booking_id,),
        )
        await db.commit()
    return True


async def list_active_bookings_for_client(client_id: int) -> list[dict[str, Any]]:
    """Future active bookings (awaiting_payment/pending_confirmation/confirmed) ordered by date."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.booking_date, b.start_time, b.end_time,
                   b.status, b.confirmation_status,
                   s.name AS service_name, m.name AS master_name
            FROM bookings b
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.client_id = ?
              AND b.status IN (?, ?, ?)
              AND (b.booking_date || ' ' || b.start_time) >= ?
            ORDER BY b.booking_date, b.start_time
            """,
            (
                client_id,
                BookingStatus.AWAITING_PAYMENT.value,
                BookingStatus.PENDING_CONFIRMATION.value,
                BookingStatus.CONFIRMED.value,
                now_str,
            ),
        )
        return [dict(r) for r in await cur.fetchall()]


async def list_booking_history_for_client(
    client_id: int, limit: int = 20,
) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.booking_date, b.start_time,
                   b.status, s.name AS service_name, m.name AS master_name
            FROM bookings b
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.client_id = ?
            ORDER BY b.booking_date DESC, b.start_time DESC
            LIMIT ?
            """,
            (client_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


# --------------- prepayment ---------------


async def has_payment_reported(booking_id: int) -> bool:
    """Check if client already reported payment (idempotency guard)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM booking_history WHERE booking_id = ? AND action = 'payment_reported_by_client' LIMIT 1",
            (booking_id,),
        )
        return await cur.fetchone() is not None


async def mark_payment_reported(booking_id: int) -> bool:
    """Log that client reported payment. Returns False if booking not in awaiting_payment."""
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM bookings WHERE id = ? AND status = ?",
            (booking_id, BookingStatus.AWAITING_PAYMENT.value),
        )
        if not await cur.fetchone():
            return False
        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) VALUES (?, 'payment_reported_by_client', NULL, ?)",
            (booking_id, now),
        )
        await db.commit()
        return True


async def confirm_payment(booking_id: int) -> bool:
    """Admin confirms payment: awaiting_payment → pending_confirmation."""
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings SET status = ?, confirmation_status = ?
            WHERE id = ? AND status = ?
            """,
            (
                BookingStatus.PENDING_CONFIRMATION.value,
                ConfirmationStatus.PENDING.value,
                booking_id,
                BookingStatus.AWAITING_PAYMENT.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) VALUES (?, 'payment_confirmed_by_admin', NULL, ?)",
            (booking_id, now),
        )
        await db.commit()
        return True


async def reject_payment(booking_id: int) -> bool:
    """Admin rejects payment: awaiting_payment → cancelled."""
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings SET status = ?, confirmation_status = ?, cancelled_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                BookingStatus.CANCELLED.value,
                ConfirmationStatus.CANCELLED.value,
                now,
                booking_id,
                BookingStatus.AWAITING_PAYMENT.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) VALUES (?, 'payment_rejected_by_admin', NULL, ?)",
            (booking_id, now),
        )
        await db.commit()
        return True


async def list_expired_payment_hold(hold_minutes: int) -> list[dict[str, Any]]:
    """Bookings in awaiting_payment whose hold time has expired."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT b.id, b.booking_date, b.start_time,
                   s.name AS service_name, m.name AS master_name,
                   c.telegram_user_id
            FROM bookings b
            JOIN clients c ON c.id = b.client_id
            JOIN services s ON s.id = b.service_id
            JOIN masters m ON m.id = b.master_id
            WHERE b.status = ?
              AND datetime(b.created_at) <= datetime('now', ?)
            """,
            (
                BookingStatus.AWAITING_PAYMENT.value,
                f"-{hold_minutes} minutes",
            ),
        )
        return [dict(r) for r in await cur.fetchall()]


async def auto_cancel_payment_hold(booking_id: int) -> bool:
    """Cancel a booking whose payment hold has expired."""
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE bookings SET status = ?, confirmation_status = ?, cancelled_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                BookingStatus.CANCELLED.value,
                ConfirmationStatus.CANCELLED.value,
                now,
                booking_id,
                BookingStatus.AWAITING_PAYMENT.value,
            ),
        )
        await db.commit()
        if cur.rowcount == 0:
            return False
        await db.execute(
            "INSERT INTO booking_history (booking_id, action, details, created_at) VALUES (?, 'auto_cancelled_payment_timeout', NULL, ?)",
            (booking_id, now),
        )
        await db.commit()
        return True


# --------------- bulk cleanup cancelled ---------------


async def count_cancelled_in_context(
    date_from: str, date_to: str, master_id: int | None = None,
) -> int:
    where = "status = 'cancelled' AND booking_date BETWEEN ? AND ?"
    params: list[Any] = [date_from, date_to]
    if master_id:
        where += " AND master_id = ?"
        params.append(master_id)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT COUNT(*) FROM bookings WHERE {where}", params,
        )
        return (await cur.fetchone())[0]


async def delete_cancelled_in_context(
    date_from: str, date_to: str, master_id: int | None = None,
) -> int:
    """Physically delete cancelled bookings. FK cascades handle related rows.
    Returns number of deleted rows."""
    where = "status = 'cancelled' AND booking_date BETWEEN ? AND ?"
    params: list[Any] = [date_from, date_to]
    if master_id:
        where += " AND master_id = ?"
        params.append(master_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA foreign_keys = ON")
        cur = await db.execute(
            f"DELETE FROM bookings WHERE {where}", params,
        )
        await db.commit()
        return cur.rowcount
