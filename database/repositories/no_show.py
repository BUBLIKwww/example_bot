import aiosqlite
from datetime import datetime, timezone

from database.connection import DB_PATH


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def get_no_show_stats(client_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT no_show_count, cancelled_late_count, updated_at "
            "FROM no_show_stats WHERE client_id = ?",
            (client_id,),
        )
        row = await cur.fetchone()
        if row:
            return dict(row)
    return {"no_show_count": 0, "cancelled_late_count": 0, "updated_at": None}


async def increment_no_show(client_id: int) -> int:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO no_show_stats (client_id, no_show_count, cancelled_late_count, updated_at)
            VALUES (?, 1, 0, ?)
            ON CONFLICT(client_id) DO UPDATE SET
                no_show_count = no_show_count + 1,
                updated_at = excluded.updated_at
            """,
            (client_id, now),
        )
        await db.commit()
        cur = await db.execute(
            "SELECT no_show_count FROM no_show_stats WHERE client_id = ?",
            (client_id,),
        )
        return (await cur.fetchone())[0]


async def increment_late_cancel(client_id: int) -> int:
    now = _now_utc()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO no_show_stats (client_id, no_show_count, cancelled_late_count, updated_at)
            VALUES (?, 0, 1, ?)
            ON CONFLICT(client_id) DO UPDATE SET
                cancelled_late_count = cancelled_late_count + 1,
                updated_at = excluded.updated_at
            """,
            (client_id, now),
        )
        await db.commit()
        cur = await db.execute(
            "SELECT cancelled_late_count FROM no_show_stats WHERE client_id = ?",
            (client_id,),
        )
        return (await cur.fetchone())[0]


async def list_no_show_top(limit: int = 20) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT ns.client_id, ns.no_show_count, ns.cancelled_late_count,
                   c.telegram_user_id, c.full_name AS client_name, c.username
            FROM no_show_stats ns
            JOIN clients c ON c.id = ns.client_id
            WHERE ns.no_show_count > 0
            ORDER BY ns.no_show_count DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [dict(r) for r in await cur.fetchall()]
