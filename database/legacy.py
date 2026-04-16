"""Миграция: старая таблица bookings → bookings_legacy → импорт в новую схему."""

import aiosqlite
from datetime import datetime, timezone

from database.connection import DB_PATH
from domain.enums import BookingStatus
from services.timeutil import add_minutes_to_time_str


async def table_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    cur = await db.execute(f"PRAGMA table_info({table})")
    rows = await cur.fetchall()
    return {r[1] for r in rows}


async def rename_flat_bookings_to_legacy_if_needed() -> bool:
    """
    Если есть старая bookings (user_id, service, ...), переименовать в bookings_legacy.
    Возвращает True, если переименовали (нужно создать новую схему bookings).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='bookings'"
        )
        if not await cur.fetchone():
            return False
        cols = await table_columns(db, "bookings")
        if "client_id" in cols:
            return False
        if "user_id" not in cols or "service" not in cols:
            return False
        await db.execute("ALTER TABLE bookings RENAME TO bookings_legacy")
        await db.commit()
    return True


async def import_legacy_rows() -> None:
    """Импорт из bookings_legacy после создания новых таблиц и сидов."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='bookings_legacy'"
        )
        if not await cur.fetchone():
            return

        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM bookings_legacy")
        legacy_rows = await cur.fetchall()
        if not legacy_rows:
            await db.execute("DROP TABLE bookings_legacy")
            await db.commit()
            return

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        m_cur = await db.execute(
            "SELECT id FROM masters WHERE active = 1 ORDER BY sort_order, id LIMIT 1"
        )
        m_row = await m_cur.fetchone()
        default_master_id = m_row[0] if m_row else None
        if default_master_id is None:
            await db.execute(
                "INSERT INTO masters (name, active, sort_order) VALUES ('Мастер (импорт)', 1, 0)"
            )
            await db.commit()
            cur_id = await db.execute("SELECT last_insert_rowid()")
            default_master_id = (await cur_id.fetchone())[0]

        for r in legacy_rows:
            tg_id = r["user_id"]
            username = r["username"]
            full_name = r["full_name"]
            service_name = r["service"]
            b_date = r["date"]
            b_time = r["time"]
            old_status = r["status"] if "status" in r.keys() else "active"
            created_at = r["created_at"] if "created_at" in r.keys() else now

            c_cur = await db.execute(
                "SELECT id FROM clients WHERE telegram_user_id = ?", (tg_id,)
            )
            crow = await c_cur.fetchone()
            if crow:
                client_id = crow[0]
            else:
                await db.execute(
                    """
                    INSERT INTO clients (telegram_user_id, username, full_name, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (tg_id, username, full_name, created_at, created_at),
                )
                await db.commit()
                cur_id = await db.execute("SELECT last_insert_rowid()")
                client_id = (await cur_id.fetchone())[0]

            s_cur = await db.execute(
                "SELECT id, duration_minutes FROM services WHERE name = ? LIMIT 1",
                (service_name,),
            )
            srow = await s_cur.fetchone()
            if srow:
                service_id, duration = srow[0], srow[1]
            else:
                await db.execute(
                    """
                    INSERT INTO services (name, duration_minutes, emoji, description, active, sort_order)
                    VALUES (?, 60, NULL, 'Импорт из старой БД', 1, 999)
                    """,
                    (service_name,),
                )
                await db.commit()
                cur_id = await db.execute("SELECT last_insert_rowid()")
                service_id = (await cur_id.fetchone())[0]
                duration = 60
                await db.execute(
                    "INSERT OR IGNORE INTO master_services (master_id, service_id) VALUES (?, ?)",
                    (default_master_id, service_id),
                )
                await db.commit()

            end_time = add_minutes_to_time_str(b_time, duration)
            status = (
                BookingStatus.CONFIRMED
                if old_status in ("active", "confirmed")
                else BookingStatus.CANCELLED
            )

            await db.execute(
                """
                INSERT INTO bookings (
                    client_id, master_id, service_id, booking_date, start_time, end_time,
                    duration_minutes, status, confirmation_status, created_at, cancelled_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'none', ?, ?)
                """,
                (
                    client_id,
                    default_master_id,
                    service_id,
                    b_date,
                    b_time,
                    end_time,
                    duration,
                    status.value,
                    created_at,
                    now if status == BookingStatus.CANCELLED else None,
                ),
            )
            await db.commit()
            cur_id = await db.execute("SELECT last_insert_rowid()")
            bid = (await cur_id.fetchone())[0]
            await db.execute(
                """
                INSERT INTO booking_history (booking_id, action, details, created_at)
                VALUES (?, 'migrated', 'from bookings_legacy', ?)
                """,
                (bid, now),
            )
            await db.commit()

        await db.execute("DROP TABLE bookings_legacy")
        await db.commit()
