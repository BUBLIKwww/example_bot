import aiosqlite
from typing import Any

from database.connection import DB_PATH


async def get_master(master_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name FROM masters WHERE id = ? AND active = 1",
            (master_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def list_masters_for_service(service_id: int) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT m.id, m.name, m.sort_order
            FROM masters m
            JOIN master_services ms ON ms.master_id = m.id AND ms.service_id = ?
            WHERE m.active = 1
            ORDER BY m.sort_order, m.id
            """,
            (service_id,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


# --------------- admin helpers ---------------


async def list_all_masters() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name, active, sort_order FROM masters ORDER BY sort_order, id",
        )
        return [dict(r) for r in await cur.fetchall()]


async def master_name_exists(name: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM masters WHERE LOWER(name) = LOWER(?) LIMIT 1",
            (name,),
        )
        return await cur.fetchone() is not None


async def create_master(name: str, sort_order: int = 0) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO masters (name, active, sort_order) VALUES (?, 1, ?)",
            (name, sort_order),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def set_master_active(master_id: int, active: bool) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE masters SET active = ? WHERE id = ?",
            (1 if active else 0, master_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def count_active_masters() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM masters WHERE active = 1")
        return (await cur.fetchone())[0]


async def get_master_by_id(master_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, name, active, sort_order FROM masters WHERE id = ?",
            (master_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_sort_order(master_id: int, sort_order: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE masters SET sort_order = ? WHERE id = ?",
            (sort_order, master_id),
        )
        await db.commit()
        return cur.rowcount > 0
