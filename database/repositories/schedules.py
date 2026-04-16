import aiosqlite
from datetime import date
from typing import Any

from database.connection import DB_PATH


async def list_work_windows(master_id: int, weekday: int) -> list[tuple[str, str]]:
    """Интервалы работы мастера в указанный день недели (0=пн)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT work_start, work_end FROM master_schedules
            WHERE master_id = ? AND weekday = ? AND active = 1
            ORDER BY work_start
            """,
            (master_id, weekday),
        )
        rows = await cur.fetchall()
        return [(r[0], r[1]) for r in rows]


async def list_breaks_for_date(master_id: int, on_date: date) -> list[dict[str, Any]]:
    """Перерывы: повторяющиеся по weekday и разовые по break_date."""
    wd = on_date.weekday()
    ds = on_date.isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT break_start, break_end FROM master_breaks
            WHERE master_id = ? AND active = 1
              AND (
                (break_date IS NULL AND weekday = ?)
                OR (break_date = ?)
              )
            ORDER BY break_start
            """,
            (master_id, wd, ds),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


# --------------- admin helpers ---------------


async def list_weekly_schedule(master_id: int) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT weekday, work_start, work_end FROM master_schedules
            WHERE master_id = ? AND active = 1
            ORDER BY weekday
            """,
            (master_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def upsert_weekly_schedule(
    master_id: int, weekday: int, start_time: str, end_time: str,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id FROM master_schedules WHERE master_id = ? AND weekday = ? AND active = 1",
            (master_id, weekday),
        )
        row = await cur.fetchone()
        if row:
            await db.execute(
                "UPDATE master_schedules SET work_start = ?, work_end = ? WHERE id = ?",
                (start_time, end_time, row[0]),
            )
        else:
            await db.execute(
                """
                INSERT INTO master_schedules (master_id, weekday, work_start, work_end, active)
                VALUES (?, ?, ?, ?, 1)
                """,
                (master_id, weekday, start_time, end_time),
            )
        await db.commit()


async def delete_weekly_schedule(master_id: int, weekday: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM master_schedules WHERE master_id = ? AND weekday = ?",
            (master_id, weekday),
        )
        await db.execute(
            "DELETE FROM master_breaks WHERE master_id = ? AND weekday = ?",
            (master_id, weekday),
        )
        await db.commit()


async def list_breaks_for_master(master_id: int) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT id, weekday, break_start, break_end FROM master_breaks
            WHERE master_id = ? AND active = 1 AND weekday IS NOT NULL
            ORDER BY weekday, break_start
            """,
            (master_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def add_weekly_break(
    master_id: int, weekday: int, start_time: str, end_time: str,
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO master_breaks (master_id, weekday, break_date, break_start, break_end, active)
            VALUES (?, ?, NULL, ?, ?, 1)
            """,
            (master_id, weekday, start_time, end_time),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def delete_break(break_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM master_breaks WHERE id = ?", (break_id,))
        await db.commit()
