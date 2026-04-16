import aiosqlite
from datetime import datetime, timezone

from config import AUTO_BLACKLIST_NO_SHOW_THRESHOLD
from database.connection import DB_PATH


def _today_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_ACTIVE_FILTER = (
    "removed_at IS NULL AND (until_date IS NULL OR until_date >= ?)"
)


async def is_blacklisted(telegram_user_id: int) -> bool:
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT 1 FROM blacklist "
            f"WHERE telegram_user_id = ? AND {_ACTIVE_FILTER} "
            f"LIMIT 1",
            (telegram_user_id, today),
        )
        return await cur.fetchone() is not None


async def add_to_blacklist(
    client_id: int,
    telegram_user_id: int,
    reason: str,
    until_date: str | None = None,
) -> int:
    """Idempotent: returns existing id if already actively blacklisted."""
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT id FROM blacklist "
            f"WHERE telegram_user_id = ? AND {_ACTIVE_FILTER} "
            f"LIMIT 1",
            (telegram_user_id, today),
        )
        row = await cur.fetchone()
        if row:
            return row[0]

        now = _now_utc()
        await db.execute(
            "INSERT INTO blacklist "
            "(client_id, telegram_user_id, reason, until_date, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (client_id, telegram_user_id, reason, until_date, now),
        )
        await db.commit()
        cur = await db.execute("SELECT last_insert_rowid()")
        return (await cur.fetchone())[0]


async def remove_from_blacklist(telegram_user_id: int) -> bool:
    now = _now_utc()
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"UPDATE blacklist SET removed_at = ? "
            f"WHERE telegram_user_id = ? AND {_ACTIVE_FILTER}",
            (now, telegram_user_id, today),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_blacklist_entry(telegram_user_id: int) -> dict | None:
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM blacklist "
            f"WHERE telegram_user_id = ? AND {_ACTIVE_FILTER} "
            f"LIMIT 1",
            (telegram_user_id, today),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def check_auto_blacklist(
    client_id: int,
    telegram_user_id: int,
    no_show_count: int,
) -> bool:
    """Auto-blacklist if threshold reached. Returns True if user is now blacklisted."""
    if no_show_count < AUTO_BLACKLIST_NO_SHOW_THRESHOLD:
        return False
    await add_to_blacklist(
        client_id, telegram_user_id, "auto_blacklist_no_show_threshold",
    )
    return True


async def list_active_blacklist() -> list[dict]:
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT bl.id, bl.telegram_user_id, bl.reason, bl.created_at, "
            f"c.full_name AS client_name, c.username "
            f"FROM blacklist bl "
            f"LEFT JOIN clients c ON c.id = bl.client_id "
            f"WHERE {_ACTIVE_FILTER} "
            f"ORDER BY bl.created_at DESC",
            (today,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_active_blacklist() -> int:
    today = _today_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT COUNT(*) FROM blacklist WHERE {_ACTIVE_FILTER}",
            (today,),
        )
        return (await cur.fetchone())[0]
