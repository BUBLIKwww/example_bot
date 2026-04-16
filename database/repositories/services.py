import aiosqlite
from typing import Any

from database.connection import DB_PATH


async def list_active_services() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT id, name, duration_minutes, emoji, description, photo_filename
            FROM services WHERE active = 1 ORDER BY sort_order, id
            """
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def get_service(service_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT id, name, duration_minutes, emoji, description, photo_filename
            FROM services WHERE id = ? AND active = 1
            """,
            (service_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


# --------------- admin: service catalog ---------------


async def list_all_services_admin() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT id, name, duration_minutes, emoji, active
            FROM services ORDER BY sort_order, id
            """
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_service_admin(service_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name, duration_minutes, emoji, active FROM services WHERE id = ?",
            (service_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def service_name_exists(name: str, exclude_id: int | None = None) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        if exclude_id is not None:
            cur = await db.execute(
                "SELECT 1 FROM services WHERE LOWER(name) = LOWER(?) AND id != ? LIMIT 1",
                (name, exclude_id),
            )
        else:
            cur = await db.execute(
                "SELECT 1 FROM services WHERE LOWER(name) = LOWER(?) LIMIT 1",
                (name,),
            )
        return await cur.fetchone() is not None


async def create_service(name: str, duration_minutes: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO services (name, duration_minutes, active, sort_order)
            VALUES (?, ?, 1, 0)
            """,
            (name, duration_minutes),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def update_service_name(service_id: int, name: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE services SET name = ? WHERE id = ?",
            (name, service_id),
        )
        await db.commit()


async def update_service_duration(service_id: int, duration_minutes: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE services SET duration_minutes = ? WHERE id = ?",
            (duration_minutes, service_id),
        )
        await db.commit()


async def set_service_active(service_id: int, active: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE services SET active = ? WHERE id = ?",
            (1 if active else 0, service_id),
        )
        await db.commit()


# --------------- admin: master ↔ service ---------------


async def list_service_ids_for_master(master_id: int) -> set[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT service_id FROM master_services WHERE master_id = ?",
            (master_id,),
        )
        return {r[0] for r in await cur.fetchall()}


async def toggle_master_service(
    master_id: int, service_id: int, currently_assigned: bool,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        if currently_assigned:
            await db.execute(
                "DELETE FROM master_services WHERE master_id = ? AND service_id = ?",
                (master_id, service_id),
            )
        else:
            await db.execute(
                "INSERT OR IGNORE INTO master_services (master_id, service_id) VALUES (?, ?)",
                (master_id, service_id),
            )
        await db.commit()
